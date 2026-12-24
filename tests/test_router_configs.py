from pathlib import Path

import pytest
import yaml

from netlab.inventory import load_inventory, parse_inventory
from netlab.render import render

INVENTORY = Path(__file__).parents[1] / "inventory" / "lab.yml"
KEY = "test-key-only"
ROUTERS = ("hq-r1", "b1-r1", "b2-r1")


@pytest.fixture(scope="module")
def nodes(tmp_path_factory):
    out = tmp_path_factory.mktemp("lab")
    render(load_inventory(INVENTORY), out, KEY)
    return out / "nodes"


def sections(config):
    """Split an FRR config into {"interface eth2": ["ip ospf cost 10", ...], ...}."""
    found, current = {}, None
    for line in config.read_text(encoding="utf-8").splitlines():
        if line.startswith(("interface ", "router ")):
            current = found.setdefault(line, [])
        elif line.startswith(" ") and current is not None:
            current.append(line.strip())
        else:
            current = None
    return found


def test_wan_interfaces_run_authenticated_ospf(nodes):
    hq = sections(nodes / "hq-r1" / "frr.conf")
    assert hq["interface eth2"] == [
        "description primary WAN link to b1",
        "ip ospf area 0",
        "ip ospf network point-to-point",
        "ip ospf cost 10",
        "ip ospf hello-interval 1",
        "ip ospf dead-interval 4",
        "ip ospf authentication message-digest",
        f"ip ospf message-digest-key 1 md5 {KEY}",
    ]


def test_costs_match_on_both_ends(nodes):
    def costs(router, ports):
        config = sections(nodes / router / "frr.conf")
        return [next(x for x in config[f"interface {p}"] if "cost" in x) for p in ports]

    primary, backup = "ip ospf cost 10", "ip ospf cost 100"
    assert costs("hq-r1", ["eth2", "eth3", "eth4", "eth5"]) == [primary, backup] * 2
    assert costs("b1-r1", ["eth2", "eth3"]) == [primary, backup]
    assert costs("b2-r1", ["eth2", "eth3"]) == [primary, backup]


@pytest.mark.parametrize("router", ROUTERS)
def test_lans_and_loopback_are_advertised_but_passive(nodes, router):
    config = sections(nodes / router / "frr.conf")
    for name in ("lo", "eth1.10", "eth1.20", "eth1.30"):
        assert {"ip ospf area 0", "ip ospf passive"} <= set(config[f"interface {name}"])
    assert "interface eth1" not in config


def test_only_hq_offers_the_default_route(nodes):
    routers = {r: sections(nodes / r / "frr.conf")["router ospf"] for r in ROUTERS}
    assert [r for r, lines in routers.items() if "default-information originate always" in lines] == ["hq-r1"]
    assert [lines[0] for lines in routers.values()] == [
        "ospf router-id 10.254.0.1",
        "ospf router-id 10.254.0.2",
        "ospf router-id 10.254.0.3",
    ]


def test_key_appears_only_in_router_ospf_configs(nodes):
    holders = {
        p.relative_to(nodes).as_posix() for p in nodes.parent.rglob("*") if p.is_file() and KEY in p.read_text("utf-8")
    }
    assert holders == {f"{r}/frr.conf" for r in ROUTERS}


def test_only_routers_get_router_files(nodes):
    for name in ("frr.conf", "firewall.sh", "routing.sh"):
        assert {p.parent.name for p in nodes.glob(f"*/{name}")} == set(ROUTERS)


@pytest.mark.parametrize("router", ROUTERS)
def test_firewall_is_applied_before_forwarding_starts(nodes, router):
    setup = (nodes / router / "setup.sh").read_text(encoding="utf-8")
    assert setup.index("firewall.sh") < setup.index("net.ipv4.ip_forward=1")


@pytest.mark.parametrize("router", ROUTERS)
def test_firewall_matches_the_guest_interface_not_its_addresses(nodes, router):
    rules = (nodes / router / "firewall.sh").read_text(encoding="utf-8")
    assert "eth1.30" in rules
    assert "eth1.10" not in rules and "eth1.20" not in rules
    assert " -s " not in rules


def test_a_lab_without_isolated_vlans_still_renders(tmp_path):
    data = yaml.safe_load(INVENTORY.read_text(encoding="utf-8"))
    for vlan in data["vlans"]:
        vlan["isolated"] = False
    render(parse_inventory(data), tmp_path, KEY)
    rules = (tmp_path / "nodes" / "b1-r1" / "firewall.sh").read_text(encoding="utf-8")
    assert "eth1." not in rules
