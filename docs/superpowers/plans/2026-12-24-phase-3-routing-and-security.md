# Phase 3 Routing and Security Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate each router's OSPF config and guest firewall, and test as much as possible before the lab is deployed.

**Architecture:** Rendering adds three files per router: `frr.conf`, `routing.sh` (loads it into FRR) and `firewall.sh` (iptables). `setup.sh` applies the firewall before it turns on forwarding, so a router never forwards unfiltered traffic. The smoke test runs the real firewall rules, with static routes standing in for OSPF.

**Tech Stack:** As in phase 1, plus iptables and FRR 10.7.1.

**Spec:** `docs/superpowers/specs/2026-12-24-network-lab-design.md`

## Global Constraints

- OSPF area 0; cost on both ends; WAN links point-to-point; hello 1, dead 4; message-digest authentication.
- LAN interfaces and the loopback are passive. Only the site holding the simulated internet originates the default route.
- Firewall rules match the guest interface, never the source address.
- The OSPF key is never committed and appears only in `frr.conf`.

## Review Focus

- Key file that is empty, too long or contains spaces: a clear error, because FRR would cut or misread it.
- Firewall script run twice: same rules, no duplicates.
- No isolated VLAN in the inventory: the output is still valid.
- A blocked ping that would have failed anyway: every block has a control showing it works with the firewall removed.
- Guest reaching a router's other addresses, not just other hosts.

### Task 1: OSPF key

**Files:** Create `netlab/keys.py`; test `tests/test_keys.py`

**Interfaces:** Produces `load_or_create_key(path: Path) -> str` and `KeyFileError`. The default path is `secrets/ospf.key`.

- [x] Write failing tests, then implement

### Task 2: OSPF and firewall output

**Files:** Create `netlab/templates/{frr.conf,routing.sh,firewall.sh}.j2`; modify `netlab/topology.py`, `netlab/render.py`, `netlab/__main__.py`, `netlab/templates/router.sh.j2`; test `tests/test_router_configs.py`

**Interfaces:** `render(lab: Lab, out: Path, ospf_key: str) -> list[Path]`. `Port` gains `cost`; `SubInterface` gains `isolated`.

- [x] Write failing tests, then implement

### Task 3: Policy smoke test

**Files:** Modify `tests/smoke_netns.py`

- [x] Test every row of the design's guest policy table across all three sites
- [x] Remove the firewall and confirm that the blocked pings then succeed

### Task 4: Deployment changes

**Files:** Modify `images/router/Dockerfile`, `scripts/lab.sh`, `scripts/setup-wsl.sh`, `README.md`, `docs/roadmap.md`

- [x] Enable `ospfd` in the router image and load the routing config during deploy
- [x] On the live lab: every neighbor is full, traffic uses the primary link, and a wrong key stops a neighbor from forming
