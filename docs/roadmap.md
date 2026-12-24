# Roadmap

A phase is done when every "done when" line has been run and its output seen. The [design](superpowers/specs/2026-12-24-network-lab-design.md) explains the decisions behind each phase.

## Phase 1: starter project

- [x] One inventory describes sites, VLANs, WAN links and the guest policy
- [x] Python generates the topology and every node's network setup
- [x] Unit tests, and a no-Docker smoke test of all 15 nodes
- [x] WSL setup script, lab script and VS Code tasks

**Done when:** unit tests and the smoke test pass.

## Phase 2: first deployment

- [x] Install Docker and Containerlab in Ubuntu (already present on the first machine, so `setup-wsl.sh` itself is still untested)
- [x] Build both images and deploy
- [x] Confirm FRR stays running on all three routers
- [x] Repeat the smoke test's checks against the real containers

**Done when:** 15 nodes are running, hosts at one site reach each other across VLANs, and every WAN link answers a ping.

## Phase 3: routing and security

- [x] Generate FRR configs: OSPF, costs, authentication, passive LANs, default route
- [x] Load them into FRR on the live lab and see every neighbor become full
- [x] Prove a wrong OSPF key stops a neighbor from forming
- [x] Generate iptables rules from the policy table in the design
- [x] Prove in the smoke test that guests are blocked internally and still reach the simulated internet
- [x] Prove the same on the live lab

**Done when:** each branch has two full OSPF neighbors, traffic uses the primary link, and every row of the policy table has been tested.

## Phase 4: validation and failover

- [x] `netlab validate`: neighbors, routes, connectivity and access rules, with a non-zero exit on failure
- [x] `netlab fault`: cut link and silent drop, always cleaned up
- [x] Measure failover and recovery times on both branches
- [x] Break each control on purpose and confirm the validator notices

**Done when:** a full run passes on a fresh lab and every deliberate break is caught.

## Phase 5: portfolio finish

- [x] GitHub Actions: unit tests, smoke test, linting, then a full lab run
- [x] README with a diagram, measured results and known limits
- [x] `docs/evidence.md` with real command output

**Done when:** someone else can clone the repository and get the same results.
