import json
from pathlib import Path

import pytest
from fakes import LAB, FakeLab

import netlab.__main__
import netlab.validate
from netlab.__main__ import main
from netlab.live import LabError, Reply
from netlab.validate import validate

HERE = Path(__file__).parent


@pytest.fixture
def live():
    return FakeLab()


def problems(live):
    return {check.title: check.problems for check in validate(LAB, live) if not check.passed}


def test_healthy_lab_passes(live):
    checks = validate(LAB, live)
    assert all(check.passed and check.total for check in checks)
    assert len(checks) == 7 + 11  # the state of the nodes, then every traffic rule


def test_real_router_output_is_understood(live):
    live.neighbors["b1-r1"] = json.loads((HERE / "data" / "b1-r1-neighbors.json").read_text("utf-8"))
    live.routes["b1-r1"] = json.loads((HERE / "data" / "b1-r1-routes.json").read_text("utf-8"))
    assert problems(live) == {}


def test_stopped_and_missing_nodes_fail(live):
    live.states["b1-sw1"] = "exited"
    del live.states["b2-sw1"]
    assert problems(live)["every node is running"] == ["b1-sw1 is exited", "b2-sw1 is missing"]


def test_a_dead_guest_is_not_reported_as_blocked(live):
    live.states["b1-guest1"] = "exited"
    found = problems(live)["guests can't reach staff or servers at any site"]
    assert len(found) == 6
    assert "couldn't test" in found[0]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda n: n["10.254.0.1"][1].update(nbrState="Init/-"), "b1-r1 eth3: neighbor 10.254.0.1 is Init"),
        (lambda n: n["10.254.0.1"].pop(1), "b1-r1 eth3: no neighbor, expected 10.254.0.1"),
        (
            lambda n: n.update({"10.254.0.9": [n["10.254.0.1"].pop(1)]}),
            "b1-r1 eth3: neighbor is 10.254.0.9, expected 10.254.0.1",
        ),
        (
            lambda n: n.update({"10.66.6.6": [{"nbrState": "Full/DR", "ifaceName": "eth1.30:10.2.30.1"}]}),
            "b1-r1 eth1.30: unexpected neighbor 10.66.6.6",
        ),
    ],
)
def test_neighbor_problems(live, change, message):
    change(live.neighbors["b1-r1"]["neighbors"])
    assert problems(live) == {"every OSPF neighbor is full": [message]}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r.update(dev="eth3"), "b1-r1 to 10.1.10.0/24 uses eth3, expected eth2"),
        (lambda r: r.update(protocol="static"), "b1-r1 to 10.1.10.0/24 was learned from static, expected ospf"),
        (lambda r: r.update(dst="10.99.0.0/24"), "b1-r1 has no route to 10.1.10.0/24"),
    ],
)
def test_route_problems(live, change, message):
    change(live.routes["b1-r1"][0])
    assert problems(live) == {"routes use the primary WAN links": [message]}


def test_routes_split_over_two_links_are_reported(live):
    route = live.routes["b1-r1"][0]
    del route["dev"]
    route["nexthops"] = [{"dev": "eth2"}, {"dev": "eth3"}]
    assert problems(live) == {
        "routes use the primary WAN links": ["b1-r1 to 10.1.10.0/24 uses eth2 and eth3, expected eth2"]
    }


def test_open_firewall_is_reported(live):
    live.open[False, "b1-guest1", "10.1.10.10"] = True
    live.open[True, "b1-guest1", "10.2.30.1"] = True
    assert problems(live) == {
        "guests can't reach staff or servers at any site": ["b1-guest1 to 10.1.10.10: got an answer, expected none"],
        "only pings reach guest gateways and the internet": ["b1-guest1 to 10.2.30.1: got an answer, expected none"],
    }


def test_lost_connectivity_is_reported(live):
    live.open[False, "b1-staff1", "10.1.20.10"] = False
    assert problems(live) == {
        "staff and servers reach each other at every site": ["b1-staff1 to 10.1.20.10: no answer"]
    }


def test_a_missing_route_is_not_reported_as_blocked(live):
    live.replies["b1-guest1"] = Reply(2, "", "ping: connect: Network unreachable")
    found = problems(live)["guests can't reach staff or servers at any site"]
    assert found[0] == "b1-guest1 to 10.1.10.10: couldn't test, ping: connect: Network unreachable"


@pytest.mark.parametrize("reply", [Reply(0, "not json", ""), Reply(1, "", "ospfd is not running"), Reply(0, "[]", "")])
def test_unusable_router_output_fails_without_a_crash(live, reply):
    live.replies["b1-r1"] = reply
    found = problems(live)
    assert "every OSPF neighbor is full" in found
    assert "routes use the primary WAN links" in found


def test_nothing_deployed_is_an_error_not_a_failure(live):
    live.states.clear()
    with pytest.raises(LabError, match="isn't running"):
        validate(LAB, live)


@pytest.mark.parametrize(
    ("broken", "code", "summary"), [(False, 0, "All 18 checks passed"), (True, 1, "1 of 18 checks failed")]
)
def test_cli_exit_codes(live, monkeypatch, capsys, broken, code, summary):
    if broken:
        live.filtering["b1-sw1"] = 0
    monkeypatch.setattr(netlab.__main__, "DockerLab", lambda name: live)
    assert main(["validate"]) == code
    assert summary in capsys.readouterr().out


def test_cli_says_when_it_could_not_check(live, monkeypatch, capsys):
    live.states.clear()
    monkeypatch.setattr(netlab.__main__, "DockerLab", lambda name: live)
    assert main(["validate"]) == 2
    assert "isn't running" in capsys.readouterr().err


ADDRESSES = "nodes have only their own interfaces and addresses"
FIREWALL = "the firewall has exactly the expected rules"
VLANS = "switch ports carry only their own VLANs"
OSPF = "OSPF runs only on authenticated WAN links"


def test_extra_interfaces_and_addresses(live):
    live.interfaces["b1-guest1"].append({"ifname": "eth0", "addr_info": [{"local": "172.20.20.5", "prefixlen": 24}]})
    live.interfaces["b1-staff1"][1]["addr_info"].append({"local": "fe80::1", "prefixlen": 64})
    live.interfaces["b1-srv1"].pop()
    assert problems(live) == {
        ADDRESSES: [
            "b1-staff1 eth1 also has fe80::1/64",
            "b1-srv1 eth1 is missing or down",
            "b1-guest1 has an unexpected interface eth0 (172.20.20.5/24)",
        ]
    }


def test_missing_address(live):
    live.interfaces["b1-r1"][0]["addr_info"].pop()
    assert problems(live) == {ADDRESSES: ["b1-r1 lo doesn't have 127.0.0.1/8"]}


def test_firewall_drift(live):
    extra = "-A FORWARD -d 10.1.20.10/32 -i eth1.30 -p tcp -m tcp --dport 22 -j ACCEPT"
    live.firewalls["b1-r1"].insert(6, extra)
    lost = live.firewalls["b2-r1"].pop()
    assert problems(live) == {FIREWALL: [f"b1-r1 has an extra rule: {extra}", f"b2-r1 lacks a rule: {lost}"]}


def test_firewall_order(live):
    rules = live.firewalls["b1-r1"]
    rules[-1], rules[-2] = rules[-2], rules[-1]
    assert problems(live) == {FIREWALL: ["b1-r1 has the right rules in the wrong order"]}


def test_switch_ports(live):
    live.vlans["b1-sw1"][3]["vlans"].append({"vlan": 10})
    live.vlans["b2-sw1"][3]["vlans"] = []
    live.vlans["b2-sw1"].append({"ifname": "eth9", "vlans": [{"vlan": 1, "vlanEnd": 9}]})
    live.filtering["hq-sw1"] = 0
    assert problems(live) == {
        VLANS: [
            "hq-sw1 doesn't filter VLANs",
            "b1-sw1 eth4 carries 10 tagged, 30 untagged, expected 30 untagged",
            "b2-sw1 eth4 carries nothing, expected 30 untagged",
            "b2-sw1 eth9 carries 1-9 tagged, expected nothing",
        ]
    }


def test_ospf_exposure(live):
    del live.ospf["b1-r1"]["eth1.30"]["timerPassiveIface"]
    del live.ospf["b1-r1"]["eth3"]["authentication"]
    live.ospf["b2-r1"]["eth3"]["authentication"] = "authenticationSimplePassword"
    assert problems(live) == {
        OSPF: [
            "b1-r1 eth3 accepts OSPF without a message-digest key",
            "b1-r1 eth1.30 isn't passive, so it talks OSPF to a LAN",
            "b2-r1 eth3 accepts OSPF without a message-digest key",
        ]
    }


@pytest.mark.parametrize("title", [ADDRESSES, FIREWALL, VLANS, OSPF])
@pytest.mark.parametrize(
    "reply", [Reply(1, "", "not found"), Reply(0, "{}", ""), Reply(0, '[{"a": 1}]', ""), Reply(0, "", "")]
)
def test_unreadable_state_fails_without_a_crash(live, title, reply):
    for name in ("b1-r1", "b1-sw1"):
        live.replies[name] = reply
    assert title in problems(live)


def test_no_route_is_not_mistaken_for_a_refused_connection(live):
    original = live.run
    failure = "* connect to 10.1.10.1 port 9 from 0.0.0.0 port 0 failed: Network unreachable"

    def run(node, *command):
        if node == "hq-staff1" and command[0] == "curl":
            return Reply(7, "", f"*   Trying 10.1.10.1:9...\n{failure}\n")
        return original(node, *command)

    live.run = run
    found = problems(live)
    assert "Network unreachable" in found["staff and servers can use TCP to their gateway"][0]
    assert "couldn't test" in found["only pings reach guest gateways and the internet"][0]


def test_a_port_that_is_down_is_named(live):
    links = live.interfaces["b1-r1"]
    down = next(i for i, link in enumerate(links) if link["ifname"] == "eth3")
    links[down] = {}  # what "ip -j addr show up" prints for an interface that is down
    assert problems(live)[ADDRESSES] == ["b1-r1 eth3 is missing or down"]


class Clock:
    def __init__(self, live, routes_after):
        self.now, self.live, self.routes_after = 0.0, live, routes_after
        self.route = live.routes["b1-r1"].pop()

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self.route and self.now >= self.routes_after:
            self.live.routes["b1-r1"].append(self.route)
            self.route = None


@pytest.mark.parametrize(("routes_after", "code"), [(5, 0), (60, 1)])
def test_waiting_for_a_fresh_lab(live, monkeypatch, routes_after, code):
    clock = Clock(live, routes_after)
    monkeypatch.setattr(netlab.validate, "time", clock)
    monkeypatch.setattr(netlab.__main__, "DockerLab", lambda name: live)
    assert main(["validate", "--wait", "30"]) == code
    assert clock.now == pytest.approx(min(routes_after, 30), abs=1)


def test_validate_does_not_wait_unless_asked(live, monkeypatch):
    clock = Clock(live, 5)
    monkeypatch.setattr(netlab.validate, "time", clock)
    monkeypatch.setattr(netlab.__main__, "DockerLab", lambda name: live)
    assert main(["validate"]) == 1
    assert clock.now == 0
