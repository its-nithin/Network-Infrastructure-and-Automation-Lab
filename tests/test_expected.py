from pathlib import Path

import pytest
import yaml

from netlab.expected import (
    expected_firewall,
    expected_interfaces,
    expected_neighbors,
    expected_routes,
    expected_vlans,
    traffic_rules,
)
from netlab.inventory import load_inventory, parse_inventory
from netlab.topology import build_topology

INVENTORY = Path(__file__).parents[1] / "inventory" / "lab.yml"


@pytest.fixture(scope="module")
def topology():
    return build_topology(load_inventory(INVENTORY))


def test_neighbors_are_known_by_port_and_router_id(topology):
    assert expected_neighbors(topology) == {
        "hq-r1": {"eth2": "10.254.0.2", "eth3": "10.254.0.2", "eth4": "10.254.0.3", "eth5": "10.254.0.3"},
        "b1-r1": {"eth2": "10.254.0.1", "eth3": "10.254.0.1"},
        "b2-r1": {"eth2": "10.254.0.1", "eth3": "10.254.0.1"},
    }


def test_routes_use_primary_links(topology):
    routes = expected_routes(topology)
    assert routes["b1-r1"] == dict.fromkeys(
        [
            "10.1.10.0/24", "10.1.20.0/24", "10.1.30.0/24", "10.254.0.1",
            "10.3.10.0/24", "10.3.20.0/24", "10.3.30.0/24", "10.254.0.3",
            "default",
        ],
        {"eth2"},
    )  # fmt: skip
    assert routes["hq-r1"]["10.2.10.0/24"] == {"eth2"}
    assert routes["hq-r1"]["10.3.10.0/24"] == {"eth4"}
    assert "default" not in routes["hq-r1"]


def test_routes_follow_costs_not_link_order():
    data = yaml.safe_load(INVENTORY.read_text(encoding="utf-8"))
    # A direct branch-to-branch link that costs less than going through HQ
    data["wan_links"] += [
        {"a": "b1", "b": "b2", "role": "primary", "cost": 5, "subnet": "10.255.0.16/30"},
        {"a": "b1", "b": "b2", "role": "backup", "cost": 50, "subnet": "10.255.0.20/30"},
    ]
    routes = expected_routes(build_topology(parse_inventory(data)))
    assert routes["b1-r1"]["10.3.10.0/24"] == {"eth4"}
    assert routes["b1-r1"]["10.1.10.0/24"] == {"eth2"}


def test_every_policy_row_is_covered(topology):
    rules = {(rule.title, rule.allowed, rule.tcp): len(rule.pairs) for rule in traffic_rules(topology)}
    assert rules == {
        ("every host reaches its gateway", True, False): 9,
        ("every WAN link answers", True, False): 4,
        ("staff and servers reach each other at every site", True, False): 30,
        ("every host reaches the simulated internet", True, False): 9,
        ("staff can reach every router address", True, False): 20,
        ("staff and servers can use TCP to their gateway", True, True): 6,
        ("guests can't reach staff or servers at any site", False, False): 18,
        ("guests can't reach guests at other sites", False, False): 6,
        ("guests can't reach any other router address", False, False): 57,
        ("staff and servers can't open connections to guests", False, False): 18,
        ("only pings reach guest gateways and the internet", False, True): 12,
    }


def test_every_blocked_source_and_target_is_also_proven_alive(topology):
    """Otherwise a dead node would look like a working firewall."""
    rules = traffic_rules(topology)
    allowed = [pair for rule in rules if rule.allowed for pair in rule.pairs]
    talks = {source for source, _ in allowed}
    answers = {target for _, target in allowed}
    host_address = {n.ports[0].address.split("/")[0]: n.name for n in topology.nodes if n.kind == "host"}
    for rule in rules:
        if not rule.allowed:
            for source, target in rule.pairs:
                assert source in talks
                # A guest never answers a request from outside, but its own pings prove it is up.
                assert target in answers or host_address[target] in talks


def test_a_lab_without_guests_has_no_empty_rules():
    data = yaml.safe_load(INVENTORY.read_text(encoding="utf-8"))
    for vlan in data["vlans"]:
        vlan["isolated"] = False
    assert all(rule.pairs for rule in traffic_rules(build_topology(parse_inventory(data))))


def node(topology, name):
    return next(n for n in topology.nodes if n.name == name)


def test_firewall_is_what_iptables_really_prints(topology):
    """Copied from the running hq-r1."""
    assert expected_firewall(node(topology, "hq-r1")) == [
        "-P INPUT ACCEPT",
        "-P FORWARD ACCEPT",
        "-P OUTPUT ACCEPT",
        "-A INPUT -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT",
        "-A INPUT -d 203.0.113.1/32 -p icmp -m icmp --icmp-type 8 -j ACCEPT",
        "-A INPUT -d 203.0.113.1/32 -j DROP",
        "-A INPUT -d 10.1.30.1/32 -i eth1.30 -p icmp -m icmp --icmp-type 8 -j ACCEPT",
        "-A INPUT -i eth1.30 -j DROP",
        "-A FORWARD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT",
        "-A FORWARD -o eth1.30 -j DROP",
        "-A FORWARD -d 10.0.0.0/8 -i eth1.30 -j DROP",
    ]


def test_interfaces(topology):
    assert expected_interfaces(node(topology, "b2-r1")) == {
        "lo": {"127.0.0.1/8", "10.254.0.3/32"},
        "eth1": set(),
        "eth1.10": {"10.3.10.1/24"},
        "eth1.20": {"10.3.20.1/24"},
        "eth1.30": {"10.3.30.1/24"},
        "eth2": {"10.255.0.10/30"},
        "eth3": {"10.255.0.14/30"},
    }
    assert expected_interfaces(node(topology, "hq-r1"))["internet0"] == {"203.0.113.1/32"}
    assert expected_interfaces(node(topology, "b1-guest1")) == {"lo": {"127.0.0.1/8"}, "eth1": {"10.2.30.10/24"}}
    assert set(expected_interfaces(node(topology, "b1-sw1"))) == {"lo", "br0", "eth1", "eth2", "eth3", "eth4"}


def test_switch_ports(topology):
    assert expected_vlans(node(topology, "b1-sw1")) == {
        "eth1": {"10 tagged", "20 tagged", "30 tagged"},
        "eth2": {"10 untagged"},
        "eth3": {"20 untagged"},
        "eth4": {"30 untagged"},
    }
