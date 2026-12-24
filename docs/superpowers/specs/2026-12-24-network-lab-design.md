# Network Infrastructure & Automation Lab: design

Approved in chat on 2026-12-24.

## Intent

Build this lab, and prove each part with a test that ran:

- A 15-node, three-site enterprise network with VLAN segmentation, inter-VLAN routing, OSPF primary and backup WAN paths, and guest isolation using Linux iptables.
- Python validation and fault-injection scripts for routing adjacencies, connectivity, access controls and WAN failover.

**Goals:** one inventory drives every config; every control has a test that can fail; the lab can be rebuilt from nothing with one command.

**Non-goals:** vendor CLIs, IPv6, router redundancy inside a site, a real internet connection, production hardening.

**This fails if** a check passes for the wrong reason. For example, guests that can't reach anything at all are not proof of guest isolation.

## Approaches considered

| Approach | Tradeoff | Outcome |
|---|---|---|
| Containerlab + FRRouting in Ubuntu WSL | Everything is text and scriptable. Linux CLIs, not Cisco IOS. | **Chosen** |
| GNS3 VM | Visual, can run Cisco images. Heavier, images must be supplied, harder to automate. | Rejected |
| Plain Linux namespaces | No Docker, but the lab tooling must be written by hand. | Rejected as the platform, used for a fast smoke test |

## Topology

Each site has 5 nodes, 15 in total: `r1` (router), `sw1` (switch), `staff1`, `srv1`, `guest1`.

| Site | ID | Role |
|---|---|---|
| `hq` | 1 | Hub |
| `b1` | 2 | Branch 1 |
| `b2` | 3 | Branch 2 |

| Item | Addressing |
|---|---|
| VLANs | staff 10, servers 20, guest 30 |
| LAN | `10.<site id>.<vlan id>.0/24`, gateway `.1`, host `.10` |
| WAN | one `/30` per link from `10.255.0.0/24`; first address on the hub side |
| Router loopback | `10.254.0.<site id>/32` |
| Simulated internet | `203.0.113.1/32` on a dummy interface on `hq-r1`, so it doesn't add a 16th node |

Interfaces: a router's `eth1` is the VLAN trunk and `eth2` onward are WAN links in inventory order. A switch's `eth1` is the trunk and `eth2` onward are access ports in VLAN order.

## Decisions

**No management network.** Every node uses `network-mode: none`. Containerlab's default `eth0` would join all 15 nodes to one shared network, so guests could go around the firewall and pings could succeed for the wrong reason. `docker exec` still works. The lab also names its own unused network, so it never shares or deletes Containerlab's default `clab` network, which other labs may use.

**IPv6 is off on every node.** An IPv4 firewall doesn't filter IPv6, so leaving it on would be a second way around guest isolation.

**Images are built ahead of time.** Nodes have no outside connection, so they can't install packages at runtime. The router image extends FRR 10.7.1; hosts and switches use a small Alpine image with the full `iproute2`.

**Generated files are never edited or committed.** Change the inventory or a template, then render again. In WSL the lab runs from `~/netlab`, which avoids the space and `&` in the project path and the permission limits of `/mnt/c`.

**OSPF (phase 3).** All in area 0. The cost is set on both ends of each WAN link: 10 primary, 100 backup. WAN links are point-to-point. LAN interfaces are passive. Neighbors authenticate with message-digest keys read from a gitignored file. Hello is 1 second and dead is 4 seconds. A cut link is detected by loss of carrier, but a silent drop is only detected by the dead timer. `hq-r1` originates the default route.

**Guest isolation (phase 3).** iptables rules match the guest *interface*, not the source address, so spoofing an address doesn't help.

| Traffic | Policy |
|---|---|
| Guest to its own gateway, ping only | Allow |
| Guest to any other router-owned internal address | Drop (`INPUT`) |
| Guest to `10.0.0.0/8`, including guests at other sites | Drop (`FORWARD`) |
| Guest to the simulated internet | Allow |
| Staff or servers opening a connection to guests | Drop |
| Replies to allowed connections | Allow |

`INPUT` rules are needed as well as `FORWARD`, because a router's own staff gateway address is delivered locally. For HQ guests the simulated internet is also local to `hq-r1`, so `INPUT` must allow it there. The address answers pings only, because it is really a router. The rules work with Ubuntu's nftables-based `iptables` in the smoke test; they also work with Alpine's version on the live lab.

**Validation and faults (phase 4).** Every "blocked" check is paired with an "allowed" check from the same host. Faults are `link-down` (cut) and `silent-drop` (`tc netem` at 100% loss). Each must move traffic to the backup, restore it to the primary, and clean up even if the check fails. Targets: 5 seconds for a cut link, 10 seconds for a silent drop. Reports show the measured times.

**Checking the validator (phase 4).** `lab.sh break-test` breaks 24 things one at a time and confirms that `validate` notices. The first version, which mostly tested traffic, missed 8 of them: OSPF authentication removed at both ends, OSPF open to guests, an unused firewall rule removed, a guest rule for one extra port, a guest rule matching an address, a guest port that also carries the staff VLAN, a management network, and IPv6 on a guest. So `validate` now also compares addresses, firewall rules, switch ports and OSPF protection with the inventory. It reads only the `filter` table, and it can't see a break that changes none of these settings and none of the tested traffic.

## Constraints

- All WSL distros share one network stack. On 2026-12-24 the `openstack-lab` interfaces were visible from Ubuntu. Docker also changes shared firewall rules, and those stay until WSL shuts down. The scripts refuse to start while `openstack-lab` is running and never stop it themselves. Another Containerlab lab and Docker Desktop ran alongside this one without a problem.
- Docker must be the Ubuntu engine, not Docker Desktop, because Containerlab needs direct access to container network namespaces.
- WSL stops an idle distro: Ubuntu stopped about 15 seconds after its last session closed when tested on 2026-12-24. An Ubuntu terminal must stay open while the lab runs.
- Docker doesn't start automatically with Ubuntu, for the same reason.
- Containerlab is pinned to 0.83.0 and checked against its published SHA256.
