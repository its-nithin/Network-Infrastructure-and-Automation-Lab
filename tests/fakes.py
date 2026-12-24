"""A pretend lab that answers like the real containers."""

import json
from pathlib import Path

from netlab.expected import (
    expected_firewall,
    expected_interfaces,
    expected_neighbors,
    expected_routes,
    traffic_rules,
)
from netlab.inventory import load_inventory
from netlab.live import Reply
from netlab.topology import build_topology

LAB = load_inventory(Path(__file__).parents[1] / "inventory" / "lab.yml")
TOPOLOGY = build_topology(LAB)
NO_SUCH_CONTAINER = Reply(1, "", "Error response from daemon: No such container: x")


class FakeLab:
    """Answers like a healthy lab. Tests then break one thing at a time."""

    def __init__(self):
        self.states = {n.name: "running" for n in TOPOLOGY.nodes}
        self.neighbors = {
            router: {
                "neighbors": {
                    peer: [
                        {"nbrState": "Full/-", "ifaceName": f"{port}:x"}
                        for port, other in ports.items()
                        if other == peer
                    ]
                    for peer in ports.values()
                }
            }
            for router, ports in expected_neighbors(TOPOLOGY).items()
        }
        self.routes = {
            router: [{"dst": dst, "dev": port, "protocol": "ospf"} for dst, (port,) in routes.items()]
            for router, routes in expected_routes(TOPOLOGY).items()
        }
        self.open = {(r.tcp, *pair): r.allowed for r in traffic_rules(TOPOLOGY) for pair in r.pairs}
        self.replies = {}
        self.interfaces = {
            n.name: [
                {
                    "ifname": name,
                    "addr_info": [
                        {"local": a.split("/")[0], "prefixlen": int(a.split("/")[1])} for a in sorted(addresses)
                    ],
                }
                for name, addresses in expected_interfaces(n).items()
            ]
            for n in TOPOLOGY.nodes
        }
        self.firewalls = {n.name: expected_firewall(n) for n in TOPOLOGY.of_kind("router")}
        self.filtering = {n.name: 1 for n in TOPOLOGY.of_kind("switch")}
        # Copied from the running b2-sw1
        access = ["PVID", "Egress Untagged"]
        self.vlans = {
            name: [
                {"ifname": "eth1", "vlans": [{"vlan": 10}, {"vlan": 20}, {"vlan": 30}]},
                {"ifname": "eth2", "vlans": [{"vlan": 10, "flags": access}]},
                {"ifname": "eth3", "vlans": [{"vlan": 20, "flags": access}]},
                {"ifname": "eth4", "vlans": [{"vlan": 30, "flags": access}]},
            ]
            for name in self.filtering
        }
        self.ospf = {
            router: {
                **{port: {"authentication": "authenticationMessageDigest"} for port in ports},
                **{port: {"timerPassiveIface": True} for port in ("lo", "eth1.10", "eth1.20", "eth1.30")},
            }
            for router, ports in expected_neighbors(TOPOLOGY).items()
        }

    def node_states(self):
        return self.states

    def run(self, node, *command):
        if self.states.get(node) != "running":
            return NO_SUCH_CONTAINER
        if node in self.replies:
            return self.replies[node]
        if command[:4] == ("ip", "-j", "addr", "show"):
            return Reply(0, json.dumps(self.interfaces[node]), "")
        if command[0] == "iptables":
            return Reply(0, "\n".join(self.firewalls[node]) + "\n", "")
        if command[0] == "bridge":
            return Reply(0, json.dumps(self.vlans[node]), "")
        if command[-1] == "br0":
            link = {"linkinfo": {"info_data": {"vlan_filtering": self.filtering[node]}}}
            return Reply(0, json.dumps([link]), "")
        if command[-1] == "show ip ospf interface json":
            return Reply(0, json.dumps({"interfaces": self.ospf[node]}), "")
        if command[0] == "vtysh":
            return Reply(0, json.dumps(self.neighbors[node]), "")
        if command[0] == "ip":
            return Reply(0, json.dumps(self.routes[node]), "")
        if command[0] == "ping":
            answered = self.open[False, node, command[-1]]
            return Reply(0 if answered else 1, "2 packets transmitted", "")
        assert command[0] == "curl"
        target = command[-1].removeprefix("http://").removesuffix(":9")
        if self.open[True, node, target]:
            return Reply(7, "", f"*   Trying {target}:9...\n* connect to {target} port 9 failed: Connection refused\n")
        return Reply(28, "", "* Connection timed out after 2001 milliseconds\n")
