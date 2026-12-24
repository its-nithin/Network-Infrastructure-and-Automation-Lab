# Network Infrastructure & Automation Lab

A 15-node, three-site enterprise network that is generated from one inventory file and checked by Python. It runs as containers in WSL, using Containerlab and FRRouting.

**Status:** phase 1 of 5. VLANs, inter-VLAN routing and the WAN cabling are generated and pass a smoke test in Linux namespaces. The container deployment has not been run yet. OSPF, guest isolation, validation and fault injection are not built yet, so **the guest VLAN is not isolated today**. See the [roadmap](docs/roadmap.md).

```
                     HQ
        r1 ── sw1 ── staff1, srv1, guest1
       //  \\
      //    \\        each branch has 2 WAN links:
     //      \\       primary (cost 10), backup (cost 100)
 Branch 1   Branch 2
 r1 ── sw1  r1 ── sw1
 3 hosts    3 hosts
```

| | HQ | Branch 1 | Branch 2 |
|---|---|---|---|
| Staff, VLAN 10 | `10.1.10.0/24` | `10.2.10.0/24` | `10.3.10.0/24` |
| Servers, VLAN 20 | `10.1.20.0/24` | `10.2.20.0/24` | `10.3.20.0/24` |
| Guest, VLAN 30 | `10.1.30.0/24` | `10.2.30.0/24` | `10.3.30.0/24` |

## Where things are

| Path | What it does |
|---|---|
| `inventory/lab.yml` | Describes the whole lab. Start here. |
| `netlab/` | Checks the inventory and generates the lab files |
| `netlab/templates/` | Setup script templates for routers, switches and hosts |
| `images/` | Container images |
| `scripts/` | WSL setup and lab control |
| `tests/` | Unit tests and the smoke test |
| `docs/` | [Design](docs/superpowers/specs/2026-12-24-network-lab-design.md), [roadmap](docs/roadmap.md) and plans |

## Develop

In PowerShell, from this folder:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest
.venv\Scripts\python -m netlab render
```

The last command writes a preview to `build/`. In VS Code, the same steps are under **Terminal > Run Task**.

The smoke test runs the generated scripts for all 15 nodes in temporary Linux namespaces. It needs no Docker or root:

```powershell
wsl -d Ubuntu -- bash scripts/lab.sh smoke
```

## Deploy

> All WSL distros share one network. Run `wsl --shutdown` before switching between this lab and another one that uses Docker or its own firewall rules. The scripts refuse to start while `openstack-lab` or Docker Desktop is running. In Docker Desktop, also turn off **Settings > Resources > WSL integration** for Ubuntu, because Containerlab needs Ubuntu's own Docker.

First time only. This installs Docker, Containerlab and a few packages in Ubuntu, and asks for your Ubuntu password:

```powershell
wsl -d Ubuntu -- bash scripts/setup-wsl.sh
wsl --shutdown
```

Then open an Ubuntu terminal in this folder, or run the VS Code task **Lab: open Ubuntu terminal**:

```powershell
wsl -d Ubuntu
```

**Keep it open while the lab runs.** WSL stops Ubuntu, and the lab with it, about 15 seconds after the last Ubuntu terminal closes. In that terminal:

```bash
bash scripts/lab.sh deploy
bash scripts/lab.sh status
bash scripts/lab.sh shell hq-staff1
bash scripts/lab.sh destroy
```

From the `hq-staff1` shell, `ping 10.1.20.10` should reach the HQ server. Branches can't be reached from HQ hosts until OSPF is added in phase 3.
