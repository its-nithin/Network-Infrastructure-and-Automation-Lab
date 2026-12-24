# Network Infrastructure & Automation Lab

[![CI](https://github.com/its-nithin/Network-Infrastructure-and-Automation-Lab/actions/workflows/ci.yml/badge.svg)](https://github.com/its-nithin/Network-Infrastructure-and-Automation-Lab/actions/workflows/ci.yml)

A 15-node enterprise network with three sites, generated from [one inventory file](inventory/lab.yml) and tested by Python. It has VLANs, OSPF over primary and backup WAN links, and a firewall that isolates guests. Everything runs in containers, using Containerlab, FRRouting and Linux iptables.

Every push deploys the whole lab on a fresh machine in GitHub Actions, fails over both branches, and breaks 24 things on purpose to prove that the tests notice.

```mermaid
flowchart TB
    subgraph hq["HQ"]
        net(["Simulated internet<br>203.0.113.1"]) --- hr["hq-r1<br>router and firewall"]
        hr --- hs["hq-sw1<br>switch"]
        hs ---|VLAN 10| h1["hq-staff1<br>10.1.10.10"]
        hs ---|VLAN 20| h2["hq-srv1<br>10.1.20.10"]
        hs ---|VLAN 30| h3["hq-guest1<br>10.1.30.10"]
    end

    subgraph b2["Branch 2"]
        b2r["b2-r1<br>router and firewall"] --- b2s["b2-sw1<br>switch"]
        b2s ---|VLAN 10| b21["b2-staff1<br>10.3.10.10"]
        b2s ---|VLAN 20| b22["b2-srv1<br>10.3.20.10"]
        b2s ---|VLAN 30| b23["b2-guest1<br>10.3.30.10"]
    end

    subgraph b1["Branch 1"]
        b1r["b1-r1<br>router and firewall"] --- b1s["b1-sw1<br>switch"]
        b1s ---|VLAN 10| b11["b1-staff1<br>10.2.10.10"]
        b1s ---|VLAN 20| b12["b1-srv1<br>10.2.20.10"]
        b1s ---|VLAN 30| b13["b1-guest1<br>10.2.30.10"]
    end

    hr ===|"primary, cost 10"| b1r
    hr -.-|"backup, cost 100"| b1r
    hr ===|"primary, cost 10"| b2r
    hr -.-|"backup, cost 100"| b2r
```

## Results

Measured on 2026-12-24 over 40 runs, 10 of each fault on each branch. Times are the median and the slowest run.

| Fault on the primary WAN link | Traffic to HQ is back after | Internet traffic is back after | Limit |
|---|---|---|---|
| Link cut | 0.04 s, slowest 0.09 s | 1.03 s, slowest 1.04 s | 5 s |
| Link up, but drops every packet | 3.87 s, slowest 4.02 s | 4.87 s, slowest 5.03 s | 10 s |

- **Failover:** all 40 runs stayed within the limit. Moving back to the repaired link never interrupted traffic for more than 0.02 seconds.
- **Validation:** 18 checks cover nodes, OSPF, routes, addresses, firewall rules, VLANs and who can reach whom.
- **Testing the tests:** the first validator missed 8 of 24 deliberate breaks, including a firewall rule that let guests use SSH on a server. It now notices all 24.

See the [failover results](docs/failover-results.md) and the [evidence](docs/evidence.md), which has the real output of every command.

## How it works

1. `inventory/lab.yml` describes the sites, VLANs, WAN links and which VLAN is isolated.
2. `netlab render` checks it and generates the topology, and the network, OSPF and firewall setup of every node.
3. `netlab validate` works out from the same inventory what a healthy lab looks like, and compares that with the running one.
4. `netlab fault` breaks a WAN link, times how long traffic is lost, and always repairs the link.

### Who can reach whom

| From | To | Result |
|---|---|---|
| Staff and servers | Staff and servers at any site, and the internet | Allowed |
| Staff and servers | Guests | Blocked |
| Guests | The internet, and pings to their own gateway | Allowed |
| Guests | Everything else: staff, servers, routers and guests at other sites | Blocked |

### Security choices

- Firewall rules match the guest interface, not the address, so a guest can't get around them by faking one.
- Routers load the firewall before they start forwarding.
- OSPF neighbors need a key, and routers never talk OSPF to a LAN. The key is random, created on first use and never committed.
- Nodes have no management network and no IPv6, because either could bypass the firewall.
- The CI workflow has read-only access, and its actions are pinned to exact commits.

## Known limits

- **It's a container lab on one computer.** The links have no real distance or load, and the OSPF timers are much faster than the defaults. Real networks will be slower.
- **It survives a broken link, not a broken router.** Each site has one router, and both WAN links end on it.
- **The internet is simulated.** It's an address on HQ's router that only answers pings. There is no NAT.
- **The firewall only isolates guests.** Staff and servers can reach each other freely.
- **OSPF authentication uses MD5**, with one key for every link. That stops accidental or casual neighbors, but it's an old algorithm.
- **The validator is a snapshot, not monitoring.** Its traffic tests use pings and one TCP port, and it reads only the firewall's `filter` table, not NAT rules.
- **Two timings are unexplained.** Internet traffic usually returns about a second after traffic to HQ, and one later run took 8 seconds to move back to the primary link, without interrupting traffic.
- **`setup-wsl.sh` hasn't been run from start to finish.** Docker and Containerlab were already installed on the development PC. CI installs Containerlab with the same code, on a machine that already has Docker.

## Run it

You need Windows with WSL 2 and Ubuntu, on an x86-64 PC. The 15 containers use less than 100 MB of memory in total.

> All WSL distros share one network. Run `wsl --shutdown` before switching between this lab and another one that uses Docker or its own firewall rules. Docker Desktop can stay open, but turn off its **Settings > Resources > WSL integration** for Ubuntu, because Containerlab needs Ubuntu's own Docker. The scripts refuse to start while a WSL distro named `openstack-lab` is running; set `NETLAB_CONFLICTING_DISTROS` to change the names.

First time only, in PowerShell, from this folder. This installs Docker, Containerlab and a few packages in Ubuntu, and asks for your Ubuntu password:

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
bash scripts/lab.sh validate --wait 30
```

| Command | What it does |
|---|---|
| `deploy` | Build the images and start all 15 nodes |
| `status` | List the nodes |
| `validate` | Run all 18 checks. Add `--wait 30` right after a deploy, because OSPF needs a few seconds. |
| `fault link-down --branch b1` | Cut the primary link of a branch and check failover |
| `fault silent-drop --branch b1` | Leave the link up but drop every packet, so that only OSPF's 4-second timer can notice |
| `fault clear` | Remove a fault that was left behind |
| `measure` | Repeat both faults 10 times on every branch. Takes about 5 minutes. |
| `break-test` | Break 24 things one at a time and confirm that `validate` notices. Takes about 5 minutes. Add a word to run only some, for example `break-test firewall`. |
| `shell hq-staff1` | Open a shell on a node |
| `destroy` | Remove all nodes |

`validate` and `fault` exit with 0 if everything passes, 1 if a check fails, and 2 if they couldn't check the lab. A test that can't run never counts as a pass, so a stopped guest isn't mistaken for a blocked one. Faults and breaks are held by the nodes themselves and undone when the command ends, even if it is killed.

To try it by hand, open a shell on `hq-staff1`: `ping 10.2.20.10` reaches the Branch 1 server. From `hq-guest1` the same ping fails, while `ping 203.0.113.1` works.

## Develop

In PowerShell, from this folder. In VS Code, most of these are also under **Terminal > Run Task**.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest
.venv\Scripts\python -m netlab render
```

The last command writes a preview to `build/`. It also creates the OSPF key in `secrets/ospf.key` the first time. Both folders hold the key and are ignored by Git, so don't share either.

The smoke test runs the generated scripts of all 15 nodes in temporary Linux namespaces, including the firewall. It needs no Docker or root, only `iptables` in Ubuntu:

```powershell
wsl -d Ubuntu -- bash scripts/lab.sh smoke
```

To lint before you push:

```powershell
.venv\Scripts\ruff check .
.venv\Scripts\ruff format .
.venv\Scripts\shellcheck -x -P SCRIPTDIR (Get-ChildItem scripts\*.sh)
```

[GitHub Actions](.github/workflows/ci.yml) runs linting, unit tests and the smoke test on every push to `main` and every pull request. If they pass, it runs the full lab.

| Path | What's in it |
|---|---|
| `inventory/lab.yml` | The whole lab. Start here. |
| `netlab/` | Python: rendering, validation, faults and measurements |
| `netlab/templates/` | Setup templates for routers, switches and hosts |
| `images/` | Container images |
| `scripts/` | Setup and lab control |
| `tests/` | Unit tests, smoke test and break test |
| `docs/` | [Design](docs/superpowers/specs/2026-12-24-network-lab-design.md), [roadmap](docs/roadmap.md), [failover results](docs/failover-results.md) and [evidence](docs/evidence.md) |
