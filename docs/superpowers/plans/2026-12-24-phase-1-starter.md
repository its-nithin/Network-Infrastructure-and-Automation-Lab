# Phase 1 Starter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate a deployable 15-node Containerlab topology from one inventory, and prove the generated VLAN setup works without Docker.

**Architecture:** `inventory.py` loads and validates YAML into frozen dataclasses. `topology.py` derives nodes, addresses and cables. `render.py` writes the Containerlab file and one setup script per node. A smoke test wires the same output together in rootless Linux namespaces.

**Tech Stack:** Python 3.13+, PyYAML, Jinja2, pytest, Containerlab 0.83.0, FRR 10.7.1, Alpine 3.25.1.

**Spec:** `docs/superpowers/specs/2026-12-24-network-lab-design.md`

## Global Constraints

- Exactly 15 nodes, named `<site>-<role>`, all with `network-mode: none`.
- Generated files use LF line endings, even when rendered on Windows.
- Scripts never stop another WSL distro.
- No OSPF or iptables output in this phase. Costs and the isolated flag are stored and validated only.
- Nothing is committed for the user.

## Review Focus

- Inventory with a misspelled or missing key: a clear `InventoryError`, not a traceback or a silent default.
- Two subnets that overlap: rejected at load.
- `--out` pointing at a folder with unrelated files: refused, nothing deleted.
- A site or VLAN removed from the inventory: its old node folder disappears on the next render.
- Names with shell characters: rejected, because names end up in shell scripts.

### Task 1: Inventory

**Files:** Create `inventory/lab.yml`, `netlab/inventory.py`; test `tests/test_inventory.py`

**Interfaces:** Produces `load_inventory(path: Path) -> Lab`, `parse_inventory(data: object) -> Lab`, `InventoryError`, and frozen dataclasses `Lab`, `Vlan`, `Site`, `WanLink`, `Internet`.

- [x] Write tests for the shipped inventory and for each rejected input
- [x] Run them and see them fail
- [x] Implement until they pass

### Task 2: Topology

**Files:** Create `netlab/topology.py`; test `tests/test_topology.py`

**Interfaces:** Consumes `Lab`. Produces `build_topology(lab: Lab) -> Topology` with `nodes: tuple[Node, ...]` and `cables: tuple[Cable, ...]`.

- [x] Write tests: 15 nodes, 16 cables, each endpoint used once, unique addresses, expected addressing
- [x] Run them and see them fail
- [x] Implement until they pass

### Task 3: Rendering and CLI

**Files:** Create `netlab/render.py`, `netlab/__main__.py`, `netlab/templates/*.sh.j2`; test `tests/test_render.py`

**Interfaces:** Consumes `Topology`. Produces `render(lab: Lab, out: Path) -> list[Path]`, and `python -m netlab render [--inventory PATH] [--out DIR]`.

- [x] Write tests: file list, no management network, LF endings, repeatable output, stale cleanup, refusal of unrelated folders
- [x] Run them and see them fail
- [x] Implement until they pass

### Task 4: Smoke test

**Files:** Create `tests/smoke_netns.py`

**Interfaces:** Consumes the rendered folder. Run as `python3 tests/smoke_netns.py [DIR]` on Linux, no root needed.

- [x] Build all nodes and cables in namespaces and run the generated scripts
- [x] Check that every host reaches its gateway and the other VLANs at its site, and that every WAN link answers
- [x] Check that the switch keeps VLANs apart on a shared subnet, and that the same pings work with VLAN filtering off

### Task 5: Lab tooling

**Files:** Create `images/*/Dockerfile`, `scripts/{common,setup-wsl,lab}.sh`, `.vscode/*.json`, `README.md`, `.gitignore`, `.gitattributes`, `requirements.txt`, `pyproject.toml`

- [x] Syntax-check every shell script in Ubuntu
- [x] Confirm `lab.sh` refuses to deploy while `openstack-lab` is running
- [x] Run the exact VS Code task commands against this folder's path
