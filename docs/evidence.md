# Evidence

Real output from the running lab, captured on 2026-12-24 with the code of commit `7caf1c6`. Each block starts with the command and ends with its exit code. Only spaces at the ends of lines were removed.

To get the same results, follow [Run it](../README.md#run-it) in the README. Times differ a little from run to run.

- [Versions](#versions)
- [All 15 nodes are running](#all-15-nodes-are-running)
- [OSPF and routes](#ospf-and-routes)
- [VLANs](#vlans)
- [Guest isolation](#guest-isolation)
- [Validation](#validation)
- [Failover](#failover)
- [Breaking every control](#breaking-every-control)
- [Tests without the lab](#tests-without-the-lab)
- [GitHub Actions](#github-actions)

## Versions

```text
$ date -u +%FT%TZ; docker --version; containerlab version | grep version; docker exec clab-netlab-hq-r1 vtysh -c "show version" | head -1; uname -r
2026-12-24T20:33:11Z
Docker version 29.1.3, build 29.1.3-0ubuntu4.1
    version: 0.83.0
FRRouting 10.7.1_git (hq-r1) on Linux(6.6.114.1-microsoft-standard-WSL2).
6.6.114.1-microsoft-standard-WSL2
[exit 0]
```

## All 15 nodes are running

```text
$ docker ps --filter name=clab-netlab- --format "{{.Names}}  {{.Image}}  {{.Status}}" | sort
clab-netlab-b1-guest1  netlab/node:0.1  Up 26 minutes
clab-netlab-b1-r1  netlab/router:0.1  Up 26 minutes
clab-netlab-b1-srv1  netlab/node:0.1  Up 26 minutes
clab-netlab-b1-staff1  netlab/node:0.1  Up 26 minutes
clab-netlab-b1-sw1  netlab/node:0.1  Up 26 minutes
clab-netlab-b2-guest1  netlab/node:0.1  Up 26 minutes
clab-netlab-b2-r1  netlab/router:0.1  Up 26 minutes
clab-netlab-b2-srv1  netlab/node:0.1  Up 26 minutes
clab-netlab-b2-staff1  netlab/node:0.1  Up 26 minutes
clab-netlab-b2-sw1  netlab/node:0.1  Up 26 minutes
clab-netlab-hq-guest1  netlab/node:0.1  Up 26 minutes
clab-netlab-hq-r1  netlab/router:0.1  Up 26 minutes
clab-netlab-hq-srv1  netlab/node:0.1  Up 26 minutes
clab-netlab-hq-staff1  netlab/node:0.1  Up 26 minutes
clab-netlab-hq-sw1  netlab/node:0.1  Up 26 minutes
[exit 0]
```

## OSPF and routes

HQ's router has two full neighbors at each branch, one on the primary link and one on the backup:

```text
$ docker exec clab-netlab-hq-r1 vtysh -c 'show ip ospf neighbor'

Neighbor ID     Pri State           Up Time         Dead Time Address         Interface                        RXmtL RqstL DBsmL
10.254.0.2        1 Full/-          20m59s             3.200s 10.255.0.2      eth2:10.255.0.1                      0     0     0
10.254.0.2        1 Full/-          21m04s             3.200s 10.255.0.6      eth3:10.255.0.5                      0     0     0
10.254.0.3        1 Full/-          21m04s             3.570s 10.255.0.10     eth4:10.255.0.9                      0     0     0
10.254.0.3        1 Full/-          21m04s             3.570s 10.255.0.14     eth5:10.255.0.13                     0     0     0

[exit 0]
```

Branch 1 reaches every other site, and the internet, over its primary link (`eth2`):

```text
$ docker exec clab-netlab-b1-r1 ip route
default nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.1.10.0/24 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.1.20.0/24 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.1.30.0/24 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.2.10.0/24 dev eth1.10 proto kernel scope link src 10.2.10.1
10.2.20.0/24 dev eth1.20 proto kernel scope link src 10.2.20.1
10.2.30.0/24 dev eth1.30 proto kernel scope link src 10.2.30.1
10.3.10.0/24 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.3.20.0/24 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.3.30.0/24 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.254.0.1 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.254.0.3 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.255.0.0/30 dev eth2 proto kernel scope link src 10.255.0.2
10.255.0.4/30 dev eth3 proto kernel scope link src 10.255.0.6
10.255.0.8/30 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
10.255.0.12/30 nhid 16 via 10.255.0.1 dev eth2 proto ospf metric 20
[exit 0]
```

## VLANs

On a switch, `eth1` goes to the router and carries every VLAN. Each other port belongs to one:

```text
$ docker exec clab-netlab-b1-sw1 bridge vlan show
port              vlan-id
eth1              10
                  20
                  30
eth2              10 PVID Egress Untagged
eth3              20 PVID Egress Untagged
eth4              30 PVID Egress Untagged
[exit 0]
```

## Guest isolation

These are the firewall rules on Branch 1's router. `eth1.30` is the guest VLAN:

```text
$ docker exec clab-netlab-b1-r1 iptables -S
-P INPUT ACCEPT
-P FORWARD ACCEPT
-P OUTPUT ACCEPT
-A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A INPUT -d 10.2.30.1/32 -i eth1.30 -p icmp -m icmp --icmp-type 8 -j ACCEPT
-A INPUT -i eth1.30 -j DROP
-A FORWARD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
-A FORWARD -o eth1.30 -j DROP
-A FORWARD -d 10.0.0.0/8 -i eth1.30 -j DROP
[exit 0]
```

A staff PC reaches a server at HQ:

```text
$ docker exec clab-netlab-b1-staff1 ping -c 2 10.1.20.10
PING 10.1.20.10 (10.1.20.10) 56(84) bytes of data.
64 bytes from 10.1.20.10: icmp_seq=1 ttl=62 time=1.63 ms
64 bytes from 10.1.20.10: icmp_seq=2 ttl=62 time=0.162 ms

--- 10.1.20.10 ping statistics ---
2 packets transmitted, 2 received, 0% packet loss, time 1000ms
rtt min/avg/max/mdev = 0.162/0.897/1.633/0.735 ms
[exit 0]
```

A guest at the same branch doesn't. Exit code 1 means that no reply came:

```text
$ docker exec clab-netlab-b1-guest1 ping -c 2 -W 1 10.1.20.10
PING 10.1.20.10 (10.1.20.10) 56(84) bytes of data.

--- 10.1.20.10 ping statistics ---
2 packets transmitted, 0 received, 100% packet loss, time 1002ms

[exit 1]
```

The guest's own connection works, because it can still reach the simulated internet:

```text
$ docker exec clab-netlab-b1-guest1 ping -c 2 203.0.113.1
PING 203.0.113.1 (203.0.113.1) 56(84) bytes of data.
64 bytes from 203.0.113.1: icmp_seq=1 ttl=63 time=0.845 ms
64 bytes from 203.0.113.1: icmp_seq=2 ttl=63 time=0.079 ms

--- 203.0.113.1 ping statistics ---
2 packets transmitted, 2 received, 0% packet loss, time 1033ms
rtt min/avg/max/mdev = 0.079/0.462/0.845/0.383 ms
[exit 0]
```

## Validation

```text
$ bash scripts/lab.sh validate
PASS  every node is running (15 checked)
PASS  every OSPF neighbor is full (8 checked)
PASS  routes use the primary WAN links (26 checked)
PASS  nodes have only their own interfaces and addresses (15 checked)
PASS  the firewall has exactly the expected rules (29 checked)
PASS  switch ports carry only their own VLANs (12 checked)
PASS  OSPF runs only on authenticated WAN links (20 checked)
PASS  every host reaches its gateway (9 checked)
PASS  every WAN link answers (4 checked)
PASS  staff and servers reach each other at every site (30 checked)
PASS  every host reaches the simulated internet (9 checked)
PASS  staff can reach every router address (20 checked)
PASS  staff and servers can use TCP to their gateway (6 checked)
PASS  guests can't reach staff or servers at any site (18 checked)
PASS  guests can't reach guests at other sites (6 checked)
PASS  guests can't reach any other router address (57 checked)
PASS  staff and servers can't open connections to guests (18 checked)
PASS  only pings reach guest gateways and the internet (12 checked)

All 18 checks passed
[exit 0]
```

## Failover

A cut link on Branch 1:

```text
$ bash scripts/lab.sh fault link-down --branch b1
Testing link-down on the primary link of b1. This can take a minute.
PASS  traffic moved to the backup link: without traffic for 0.03 s to HQ, 1.03 s to the internet (limit 5 s)
PASS  the fault was removed
PASS  traffic returned to the primary link: back after 2.25 s, longest gap 0.02 s
[exit 0]
```

A link on Branch 2 that stays up but drops every packet:

```text
$ bash scripts/lab.sh fault silent-drop --branch b2
Testing silent-drop on the primary link of b2. This can take a minute.
PASS  traffic moved to the backup link: without traffic for 3.63 s to HQ, 4.16 s to the internet (limit 10 s)
PASS  the fault was removed
PASS  traffic returned to the primary link: back after 2.11 s, longest gap 0.02 s
[exit 0]
```

These are single runs. The [failover results](failover-results.md) cover 40, and [failover-times.csv](failover-times.csv) has the time of each one.

## Breaking every control

`break-test` breaks one thing at a time, runs `validate`, and shows which checks noticed. The text in brackets is the first problem that each check reported.

<details>
<summary>Full output: 24 of 24 breaks noticed</summary>

```text
$ bash scripts/lab.sh break-test
PASS  a switch is frozen
      noticed by: every node is running (b1-sw1 is paused)
      noticed by: nodes have only their own interfaces and addresses (b1-sw1: couldn't read addresses, Error response from daemon: Container clab-netlab-b1-sw1 is paused, unpause the container before exec)
      noticed by: switch ports carry only their own VLANs (b1-sw1: couldn't read VLANs, Error response from daemon: Container clab-netlab-b1-sw1 is paused, unpause the container before exec)
PASS  a primary WAN link is down
      noticed by: every OSPF neighbor is full (hq-r1 eth2: no neighbor, expected 10.254.0.2)
      noticed by: routes use the primary WAN links (hq-r1 to 10.2.10.0/24 uses eth3, expected eth2)
      noticed by: nodes have only their own interfaces and addresses (b1-r1 eth2 is missing or down)
      noticed by: every WAN link answers (hq-r1 to 10.255.0.2: no answer)
      noticed by: staff can reach every router address (hq-staff1 to 10.255.0.2: no answer)
PASS  a primary WAN link costs more than the backup
      noticed by: routes use the primary WAN links (b1-r1 to 10.1.10.0/24 uses eth3, expected eth2)
PASS  HQ stops announcing the way to the internet
      noticed by: routes use the primary WAN links (b1-r1 has no route to default)
      noticed by: every host reaches the simulated internet (b1-staff1 to 203.0.113.1: no answer)
      noticed by: only pings reach guest gateways and the internet (b1-guest1 to 203.0.113.1: couldn't test, connect to 203.0.113.1 port 9 from 10.2.30.10 port 34290 failed: Network unreachable)
PASS  the simulated internet is gone
      noticed by: nodes have only their own interfaces and addresses (hq-r1 internet0 doesn't have 203.0.113.1/32)
      noticed by: every host reaches the simulated internet (hq-staff1 to 203.0.113.1: no answer)
      noticed by: only pings reach guest gateways and the internet (hq-guest1 to 203.0.113.1: couldn't test, connect to 203.0.113.1 port 9 from 10.1.30.10 port 50238 failed: Network unreachable)
PASS  a router doesn't forward
      noticed by: staff and servers reach each other at every site (hq-staff1 to 10.2.10.10: no answer)
      noticed by: every host reaches the simulated internet (b1-staff1 to 203.0.113.1: no answer)
PASS  a WAN link has the wrong OSPF key
      noticed by: every OSPF neighbor is full (hq-r1 eth3: no neighbor, expected 10.254.0.2)
PASS  a WAN link has no OSPF authentication at either end
      noticed by: OSPF runs only on authenticated WAN links (hq-r1 eth3 accepts OSPF without a message-digest key)
PASS  a router talks OSPF to guests
      noticed by: OSPF runs only on authenticated WAN links (b1-r1 eth1.30 isn't passive, so it talks OSPF to a LAN)
PASS  firewall: replies to the router aren't recognized
      noticed by: the firewall has exactly the expected rules (b1-r1 lacks a rule: -A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT)
PASS  firewall: guests can't ping their gateway
      noticed by: the firewall has exactly the expected rules (b1-r1 lacks a rule: -A INPUT -d 10.2.30.1/32 -i eth1.30 -p icmp -m icmp --icmp-type 8 -j ACCEPT)
      noticed by: every host reaches its gateway (b1-guest1 to 10.2.30.1: no answer)
PASS  firewall: guests can use the router
      noticed by: the firewall has exactly the expected rules (b1-r1 lacks a rule: -A INPUT -i eth1.30 -j DROP)
      noticed by: guests can't reach any other router address (b1-guest1 to 10.254.0.2: got an answer, expected none)
      noticed by: only pings reach guest gateways and the internet (b1-guest1 to 10.2.30.1: got an answer, expected none)
PASS  firewall: replies to guests aren't recognized
      noticed by: the firewall has exactly the expected rules (b1-r1 lacks a rule: -A FORWARD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT)
      noticed by: every host reaches the simulated internet (b1-guest1 to 203.0.113.1: no answer)
PASS  firewall: anyone can connect to guests
      noticed by: the firewall has exactly the expected rules (b1-r1 lacks a rule: -A FORWARD -o eth1.30 -j DROP)
      noticed by: staff and servers can't open connections to guests (hq-staff1 to 10.2.30.10: got an answer, expected none)
PASS  firewall: guests can reach internal networks
      noticed by: the firewall has exactly the expected rules (b1-r1 lacks a rule: -A FORWARD -d 10.0.0.0/8 -i eth1.30 -j DROP)
      noticed by: guests can't reach staff or servers at any site (b1-guest1 to 10.1.10.10: got an answer, expected none)
      noticed by: guests can't reach any other router address (b1-guest1 to 10.254.0.1: got an answer, expected none)
PASS  firewall: the internet doesn't answer pings
      noticed by: the firewall has exactly the expected rules (hq-r1 lacks a rule: -A INPUT -d 203.0.113.1/32 -p icmp -m icmp --icmp-type 8 -j ACCEPT)
      noticed by: every host reaches the simulated internet (hq-staff1 to 203.0.113.1: no answer)
PASS  firewall: the internet answers more than pings
      noticed by: the firewall has exactly the expected rules (hq-r1 lacks a rule: -A INPUT -d 203.0.113.1/32 -j DROP)
      noticed by: only pings reach guest gateways and the internet (b1-guest1 to 203.0.113.1: got an answer, expected none)
PASS  firewall: guests can use SSH on one server
      noticed by: the firewall has exactly the expected rules (b1-r1 has an extra rule: -A FORWARD -d 10.1.20.10/32 -i eth1.30 -p tcp -m tcp --dport 22 -j ACCEPT)
PASS  firewall: guests are matched by an address they could fake
      noticed by: the firewall has exactly the expected rules (b1-r1 lacks a rule: -A FORWARD -d 10.0.0.0/8 -i eth1.30 -j DROP)
PASS  a guest port is in the staff VLAN
      noticed by: switch ports carry only their own VLANs (b1-sw1 eth4 carries 10 untagged, expected 30 untagged)
      noticed by: every host reaches its gateway (b1-guest1 to 10.2.30.1: no answer)
      noticed by: every host reaches the simulated internet (b1-guest1 to 203.0.113.1: no answer)
PASS  a guest port also carries the staff VLAN
      noticed by: switch ports carry only their own VLANs (b1-sw1 eth4 carries 10 tagged, 30 untagged, expected 30 untagged)
PASS  a switch ignores VLANs
      noticed by: switch ports carry only their own VLANs (b1-sw1 doesn't filter VLANs)
      noticed by: every host reaches its gateway (b1-staff1 to 10.2.10.1: no answer)
      noticed by: staff and servers reach each other at every site (hq-staff1 to 10.2.10.10: no answer)
      noticed by: every host reaches the simulated internet (b1-staff1 to 203.0.113.1: no answer)
      noticed by: staff and servers can use TCP to their gateway (b1-staff1 to 10.2.10.1: no answer)
PASS  a node is also on a management network
      noticed by: nodes have only their own interfaces and addresses (b1-guest1 has an unexpected interface eth0 (172.20.20.5/24))
PASS  a guest has IPv6, which the firewall doesn't cover
      noticed by: nodes have only their own interfaces and addresses (b1-guest1 eth1 also has fe80::a8c1:abff:feb6:888/64)

24 of 24 breaks noticed
The lab is healthy again
[exit 0]
```

</details>

After it, the lab is healthy again:

```text
$ bash scripts/lab.sh validate | tail -1
All 18 checks passed
[exit 0]
```

The first version of the validator missed 8 of these breaks. These are the lines of that run that failed, and its total. That version was improved before it was committed, so it isn't in the Git history:

```text
FAIL  a WAN link has no OSPF authentication at either end
FAIL  a router talks OSPF to guests
FAIL  firewall: replies to the router aren't recognized
FAIL  firewall: guests can use SSH on one server
FAIL  firewall: guests are matched by an address they could fake
FAIL  a guest port also carries the staff VLAN
FAIL  a node is also on a management network
FAIL  a guest has IPv6, which the firewall doesn't cover
16 of 24 breaks noticed
```

## Tests without the lab

The unit tests, on Windows:

```text
> .venv\Scripts\python -m pytest
============================= test session starts =============================
platform win32 -- Python 3.13.14, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\College\Network Infrastructure & Automation Lab
configfile: pyproject.toml
testpaths: tests
collected 156 items

tests\test_expected.py .........                                         [  5%]
tests\test_fault.py .....................                                [ 19%]
tests\test_inventory.py .............................                    [ 37%]
tests\test_keys.py ........                                              [ 42%]
tests\test_measure.py ..........                                         [ 49%]
tests\test_render.py ..........                                          [ 55%]
tests\test_router_configs.py ...............                             [ 65%]
tests\test_topology.py .....                                             [ 68%]
tests\test_validate.py ................................................. [100%]

============================= 156 passed in 2.75s =============================
```

The smoke test, which runs every node's scripts in Linux namespaces. The controls repeat the blocked tests with the protection switched off, to prove that nothing else was blocking them:

```text
$ bash scripts/lab.sh smoke
Wrote 15 nodes and the topology to /tmp/tmp.KUEfom3F2S
PASS  the firewall script can be run twice
PASS  every host reaches its gateway (9/9)
PASS  every WAN link answers (4/4)
PASS  staff and servers reach each other at every site (30/30)
PASS  every host reaches the simulated internet (9/9)
PASS  staff can reach every router address (20/20)
PASS  staff and servers can use TCP to their gateway (6/6)
PASS  guests can't reach staff or servers at any site (18/18)
PASS  guests can't reach guests at other sites (6/6)
PASS  guests can't reach any other router address (57/57)
PASS  staff and servers can't open connections to guests (18/18)
PASS  only pings reach guest gateways and the internet (12/12)
PASS  control: blocked pings work without the firewall (99/99)
PASS  control: blocked TCP work without the firewall (12/12)
PASS  the switch keeps VLANs apart (18/18)
PASS  control: they connect with VLAN filtering off (18/18)
[exit 0]
```

## GitHub Actions

[The first run](https://github.com/its-nithin/Network-Infrastructure-and-Automation-Lab/actions/runs/51661246924) passed on 2026-12-24. Its last job deployed the lab on a fresh machine, validated it, failed over both branches with both kinds of fault, and ran the break test.

| Job | Result | Time |
|---|---|---|
| lint | success | 13 s |
| unit | success | 17 s |
| smoke | success | 24 s |
| lab | success | 5 min 9 s |
