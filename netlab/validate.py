"""Check a running lab against what the inventory says it should do."""

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from netlab.expected import (
    TrafficRule,
    expected_firewall,
    expected_interfaces,
    expected_neighbors,
    expected_routes,
    expected_vlans,
    traffic_rules,
)
from netlab.inventory import Lab
from netlab.live import LiveLab, ProbeError, read_json, reason, require_running
from netlab.topology import Topology, build_topology

WORKERS = 32  # tests at once; most of them just wait for an answer that never comes
SHOWN = 5  # problems printed for each check
UNREADABLE = (ProbeError, KeyError, IndexError, TypeError, ValueError, AttributeError)  # odd command output


@dataclass(frozen=True)
class Check:
    title: str
    total: int
    problems: list[str]

    @property
    def passed(self) -> bool:
        return self.total > 0 and not self.problems


def validate(lab: Lab, live: LiveLab, wait: float = 0) -> list[Check]:
    """Check everything. Routers need a moment after a deploy, so first wait up to `wait` seconds for them."""
    topology = build_topology(lab)
    states = require_running(lab.name, live)
    end = time.time() + wait
    while time.time() < end and not (check_neighbors(topology, live).passed and check_routes(topology, live).passed):
        time.sleep(0.5)
    down = [f"{n.name} is {states.get(n.name, 'missing')}" for n in topology.nodes if states.get(n.name) != "running"]
    checks = [
        Check("every node is running", len(topology.nodes), down),
        check_neighbors(topology, live),
        check_routes(topology, live),
        _check_interfaces(topology, live),
        _check_firewall(topology, live),
        _check_vlans(topology, live),
        _check_ospf_exposure(topology, live),
    ]
    with ThreadPoolExecutor(WORKERS) as pool:
        waiting = [(rule, _start_probes(rule, live, pool)) for rule in traffic_rules(topology)]
        checks += [Check(rule.title, len(rule.pairs), [p for p in found if p]) for rule, found in waiting]
    return checks


def report(checks: list[Check]) -> bool:
    for check in checks:
        print(f"{'PASS' if check.passed else 'FAIL'}  {check.title} ({check.total} checked)")
        for problem in check.problems[:SHOWN]:
            print(f"      {problem}")
        if len(check.problems) > SHOWN:
            print(f"      and {len(check.problems) - SHOWN} more")
    failed = sum(not check.passed for check in checks)
    print(f"\n{failed} of {len(checks)} checks failed" if failed else f"\nAll {len(checks)} checks passed")
    return not failed


def check_neighbors(topology: Topology, live: LiveLab) -> Check:
    problems, total = [], 0
    for router, ports in expected_neighbors(topology).items():
        total += len(ports)
        try:
            output = read_json(live.run(router, "vtysh", "-c", "show ip ospf neighbor json"), dict)
            actual = {
                entry["ifaceName"].split(":")[0]: (router_id, entry["nbrState"].split("/")[0])
                for router_id, entries in output["neighbors"].items()
                for entry in entries
            }
        except UNREADABLE as error:
            problems.append(f"{router}: couldn't read OSPF neighbors, {error}")
            continue
        for port, wanted in ports.items():
            router_id, state = actual.pop(port, (None, None))
            if router_id is None:
                problems.append(f"{router} {port}: no neighbor, expected {wanted}")
            elif router_id != wanted:
                problems.append(f"{router} {port}: neighbor is {router_id}, expected {wanted}")
            elif state != "Full":
                problems.append(f"{router} {port}: neighbor {router_id} is {state}")
        problems += [f"{router} {port}: unexpected neighbor {found}" for port, (found, _) in actual.items()]
    return Check("every OSPF neighbor is full", total, problems)


def check_routes(topology: Topology, live: LiveLab) -> Check:
    problems, total = [], 0
    for router, routes in expected_routes(topology).items():
        total += len(routes)
        try:
            # The kernel's table, because that is what actually moves packets.
            table = read_json(live.run(router, "ip", "-j", "route", "show"), list)
            actual = {
                route["dst"]: (route.get("protocol"), {hop["dev"] for hop in route.get("nexthops", [route])})
                for route in table
            }
        except UNREADABLE as error:
            problems.append(f"{router}: couldn't read routes, {error}")
            continue
        for network, wanted in routes.items():
            protocol, ports = actual.get(network, (None, set()))
            if not ports:
                problems.append(f"{router} has no route to {network}")
            elif protocol != "ospf":
                problems.append(f"{router} to {network} was learned from {protocol}, expected ospf")
            elif ports != wanted:
                problems.append(f"{router} to {network} uses {_names(ports)}, expected {_names(wanted)}")
    return Check("routes use the primary WAN links", total, problems)


# Traffic tests can't see everything: a rule for one other port, or a protection that nobody is attacking yet.
# The checks below read the settings themselves.


def _check_interfaces(topology: Topology, live: LiveLab) -> Check:
    problems = []
    for node in topology.nodes:
        try:
            # Any IPv6 address counts as unexpected, because the firewall covers only IPv4.
            actual = {
                link["ifname"]: {f"{a['local']}/{a['prefixlen']}" for a in link["addr_info"]}
                for link in read_json(live.run(node.name, "ip", "-j", "addr", "show", "up"), list)
                if link  # an interface that is down is printed as {}
            }
        except UNREADABLE as error:
            problems.append(f"{node.name}: couldn't read addresses, {error}")
            continue
        for name, wanted in expected_interfaces(node).items():
            if name not in actual:
                problems.append(f"{node.name} {name} is missing or down")
                continue
            addresses = actual.pop(name)
            problems += [f"{node.name} {name} doesn't have {a}" for a in sorted(wanted - addresses)]
            problems += [f"{node.name} {name} also has {a}" for a in sorted(addresses - wanted)]
        problems += [
            f"{node.name} has an unexpected interface {name} ({', '.join(sorted(addresses)) or 'no address'})"
            for name, addresses in actual.items()
        ]
    return Check("nodes have only their own interfaces and addresses", len(topology.nodes), problems)


def _check_firewall(topology: Topology, live: LiveLab) -> Check:
    problems, total = [], 0
    for router in topology.of_kind("router"):
        wanted = expected_firewall(router)
        total += len(wanted)
        reply = live.run(router.name, "iptables", "-S")
        if reply.code:
            problems.append(f"{router.name}: couldn't read the firewall, {reason(reply)}")
            continue
        actual = reply.out.splitlines()
        lacks = [f"{router.name} lacks a rule: {rule}" for rule in wanted if rule not in actual]
        extra = [f"{router.name} has an extra rule: {rule}" for rule in actual if rule not in wanted]
        problems += lacks + extra
        if not lacks and not extra and actual != wanted:
            problems.append(f"{router.name} has the right rules in the wrong order")
    return Check("the firewall has exactly the expected rules", total, problems)


def _check_vlans(topology: Topology, live: LiveLab) -> Check:
    problems, total = [], 0
    for switch in topology.of_kind("switch"):
        wanted = expected_vlans(switch)
        total += len(wanted)
        try:
            bridge = read_json(live.run(switch.name, "ip", "-j", "-d", "link", "show", "dev", "br0"), list)
            filtering = bridge[0]["linkinfo"]["info_data"]["vlan_filtering"]
            table = read_json(live.run(switch.name, "bridge", "-j", "vlan", "show"), list)
            actual = {port["ifname"]: {_vlan(v) for v in port["vlans"]} for port in table}
        except UNREADABLE as error:
            problems.append(f"{switch.name}: couldn't read VLANs, {error}")
            continue
        if not filtering:
            problems.append(f"{switch.name} doesn't filter VLANs")
        for port in sorted(wanted.keys() | actual.keys()):
            carries, should = actual.get(port, set()), wanted.get(port, set())
            if carries != should:
                problems.append(f"{switch.name} {port} carries {_listed(carries)}, expected {_listed(should)}")
    return Check("switch ports carry only their own VLANs", total, problems)


def _vlan(entry: dict) -> str:
    vlan = f"{entry['vlan']}-{entry['vlanEnd']}" if "vlanEnd" in entry else str(entry["vlan"])
    flags = set(entry.get("flags", []))
    if not flags:
        return f"{vlan} tagged"
    return f"{vlan} untagged" if flags == {"PVID", "Egress Untagged"} else f"{vlan} {' '.join(sorted(flags))}"


def _check_ospf_exposure(topology: Topology, live: LiveLab) -> Check:
    problems, total = [], 0
    for router, wan_ports in expected_neighbors(topology).items():
        try:
            output = read_json(live.run(router, "vtysh", "-c", "show ip ospf interface json"), dict)
            actual = {name: dict(settings) for name, settings in output["interfaces"].items()}
        except UNREADABLE as error:
            problems.append(f"{router}: couldn't read OSPF interfaces, {error}")
            continue
        total += len(actual)
        for port, settings in sorted(actual.items(), key=lambda item: item[0] not in wan_ports):
            if port in wan_ports:
                if settings.get("authentication") != "authenticationMessageDigest":
                    problems.append(f"{router} {port} accepts OSPF without a message-digest key")
            elif not settings.get("timerPassiveIface"):
                problems.append(f"{router} {port} isn't passive, so it talks OSPF to a LAN")
    return Check("OSPF runs only on authenticated WAN links", total, problems)


def _start_probes(rule: TrafficRule, live: LiveLab, pool: ThreadPoolExecutor) -> Iterator[str | None]:
    probe = _tcp_answers if rule.tcp else _ping_answers

    def problem(pair: tuple[str, str]) -> str | None:
        source, target = pair
        try:
            answered = probe(live, source, target)
        except ProbeError as error:
            return f"{source} to {target}: couldn't test, {error}"
        if answered == rule.allowed:
            return None
        return f"{source} to {target}: " + ("no answer" if rule.allowed else "got an answer, expected none")

    return pool.map(problem, rule.pairs)


def _ping_answers(live: LiveLab, source: str, target: str) -> bool:
    reply = live.run(source, "ping", "-n", "-c", "2", "-i", "0.2", "-W", "1", target)
    if reply.code == 0:
        return True
    # A missing container also exits with 1, so check that ping really sent something.
    if reply.code == 1 and "packets transmitted" in reply.out:
        return False
    raise ProbeError(reason(reply))


def _tcp_answers(live: LiveLab, source: str, target: str) -> bool:
    """Nothing listens on port 9, so a reachable address refuses at once and a blocked one stays silent."""
    reply = live.run(source, "curl", "-sv", "--noproxy", "*", "-o", "/dev/null", "-m", "2", f"http://{target}:9")
    if reply.code in (0, 52, 56) or (reply.code == 7 and "Connection refused" in reply.err):
        return True  # connected, cut off after connecting, or refused
    if reply.code == 28:  # timed out
        return False
    # Exit code 7 also covers "Network unreachable", which says nothing about the firewall.
    failures = [line.removeprefix("* ") for line in reply.err.splitlines() if " failed: " in line]
    raise ProbeError(failures[0] if failures else reason(reply))


def _listed(vlans: set[str]) -> str:
    return ", ".join(sorted(vlans)) or "nothing"


def _names(ports: set[str]) -> str:
    return " and ".join(sorted(ports)) or "nothing"
