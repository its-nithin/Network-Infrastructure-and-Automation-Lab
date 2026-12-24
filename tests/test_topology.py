from collections import Counter
from pathlib import Path

import pytest

from netlab.inventory import load_inventory
from netlab.topology import build_topology

INVENTORY = Path(__file__).parents[1] / "inventory" / "lab.yml"


@pytest.fixture(scope="module")
def topology():
    return build_topology(load_inventory(INVENTORY))


@pytest.fixture(scope="module")
def nodes(topology):
    return {n.name: n for n in topology.nodes}


def test_fifteen_nodes_five_per_site(topology, nodes):
    assert len(topology.nodes) == len(nodes) == 15
    assert Counter(n.site for n in topology.nodes) == {"hq": 5, "b1": 5, "b2": 5}
    assert Counter(n.kind for n in topology.nodes) == {"router": 3, "switch": 3, "host": 9}


def test_every_cable_end_exists_and_is_used_once(topology, nodes):
    ends = [end for cable in topology.cables for end in (cable.a, cable.b)]
    assert len(topology.cables) == 16  # 4 inside each site, plus 4 WAN links
    assert max(Counter(ends).values()) == 1
    declared = {(n.name, port.name) for n in topology.nodes for port in n.ports}
    assert set(ends) == declared


def test_addresses_are_unique(topology):
    addresses = [a.split("/")[0] for n in topology.nodes for a in n.addresses]
    assert len(addresses) == len(set(addresses)) == 9 + 9 + 8 + 3 + 1


def test_addressing_follows_the_design(nodes):
    assert nodes["b1-staff1"].addresses == ("10.2.10.10/24",)
    assert nodes["b1-staff1"].gateway == "10.2.10.1"
    assert nodes["hq-r1"].addresses == (
        "10.254.0.1/32",
        "10.1.10.1/24",
        "10.1.20.1/24",
        "10.1.30.1/24",
        "10.255.0.1/30",
        "10.255.0.5/30",
        "10.255.0.9/30",
        "10.255.0.13/30",
        "203.0.113.1/32",
    )
    assert nodes["b2-r1"].addresses[-2:] == ("10.255.0.10/30", "10.255.0.14/30")


def test_switch_ports(nodes):
    ports = nodes["hq-sw1"].ports
    assert [(p.name, p.access_vlan) for p in ports] == [
        ("eth1", None),
        ("eth2", 10),
        ("eth3", 20),
        ("eth4", 30),
    ]
