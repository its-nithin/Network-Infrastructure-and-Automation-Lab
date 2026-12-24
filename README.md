# Network Infrastructure & Automation Lab

[![CI](https://github.com/its-nithin/Network-Infrastructure-and-Automation-Lab/actions/workflows/ci.yml/badge.svg)](https://github.com/its-nithin/Network-Infrastructure-and-Automation-Lab/actions/workflows/ci.yml)

A 15-node, three-site enterprise network that is generated from one inventory file and checked by Python. It runs as containers in WSL, using Containerlab and FRRouting.

**Status:** phases 1 to 4 of 5 are done. The lab was deployed on 2026-12-24 with all 15 nodes running. OSPF neighbors, primary WAN paths, VLAN routing and guest isolation were checked on the live containers. `netlab validate` now repeats those checks on demand. `netlab fault` breaks a primary WAN link and checks that traffic moves to the backup and returns. In 40 measured runs over both branches, traffic was back within 1.04 seconds of a cut link and 5.03 seconds of a silent drop. See the [failover results](docs/failover-results.md). The validator noticed all 24 deliberate breaks in `lab.sh break-test`. Next is the portfolio finish; see the [roadmap](docs/roadmap.md).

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

Rendering creates a random OSPF key in `secrets/ospf.key` the first time. That file and `build/` hold the key and are ignored by Git, so don't share either.

The smoke test runs the generated scripts for all 15 nodes in temporary Linux namespaces, including the guest firewall. It needs no Docker or root, only `iptables` in Ubuntu:

```powershell
wsl -d Ubuntu -- bash scripts/lab.sh smoke
```

GitHub Actions runs [the same checks](.github/workflows/ci.yml) on every push to `main` and every pull request: linting, unit tests and the smoke test. If they pass, it deploys all 15 nodes on a fresh machine, validates them, fails over both branches and runs `break-test`. To lint before you push:

```powershell
.venv\Scripts\ruff check .
.venv\Scripts\ruff format .
.venv\Scripts\shellcheck -x -P SCRIPTDIR (Get-ChildItem scripts\*.sh)
```

## Deploy

> All WSL distros share one network. Run `wsl --shutdown` before switching between this lab and another one that uses Docker or its own firewall rules. The scripts refuse to start while `openstack-lab` is running. Docker Desktop can stay open, but turn off its **Settings > Resources > WSL integration** for Ubuntu, because Containerlab needs Ubuntu's own Docker.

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
bash scripts/lab.sh validate
bash scripts/lab.sh fault link-down --branch b1
bash scripts/lab.sh fault silent-drop --branch b1
bash scripts/lab.sh measure
bash scripts/lab.sh break-test
bash scripts/lab.sh shell hq-staff1
bash scripts/lab.sh destroy
```

`validate` checks every node, OSPF neighbor and route, and tests who can reach whom. It also compares each node's addresses, firewall rules, switch ports and OSPF protection with the inventory, because traffic tests can't see a hole that nobody is using yet. It exits with 0 if everything passes, 1 if any check fails, and 2 if it couldn't check the lab. A test that can't run counts as a failure, so a stopped guest is never mistaken for a blocked one. OSPF needs a few seconds after `deploy`, so use `validate --wait 30` then.

`fault` breaks a branch's primary WAN link while a staff PC pings a server at HQ and the simulated internet:

- `link-down` cuts the link. Both routers notice at once. Traffic must be back within 5 seconds.
- `silent-drop` leaves the link up but drops every packet, so only OSPF's 4-second dead timer can notice. Traffic must be back within 10 seconds.

It refuses to start on an unhealthy lab. It uses the same exit codes as `validate`. The routers hold the fault and undo it when the command ends, even if it is killed. If a fault is ever left behind, run `bash scripts/lab.sh fault clear`.

`measure` repeats both faults 10 times on every branch and prints a table of the times. It takes about 5 minutes.

`break-test` checks the validator itself: it breaks 24 things one at a time, such as a firewall rule or an OSPF key, and confirms that `validate` notices each one. Every break is undone, even if the test is killed. It takes about 5 minutes. To try only some, add a word from their titles, for example `break-test firewall`.

From the `hq-staff1` shell, `ping 10.2.20.10` should reach the Branch 1 server. From `hq-guest1`, the same ping should fail while `ping 203.0.113.1` works. To see a router's neighbors, run `vtysh -c 'show ip ospf neighbor'` in its shell.
