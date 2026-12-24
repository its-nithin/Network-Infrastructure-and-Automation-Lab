"""Break a branch's primary WAN link, watch traffic move to the backup and back, and always clean up.

The fault is held by a script inside the router, which undoes it as soon as its input closes.
So it is undone even if this program is killed.
"""

import re
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from itertools import pairwise

from netlab.expected import bare, expected_neighbors
from netlab.inventory import Lab
from netlab.live import LabError, LiveLab, Session, read_json, require_running
from netlab.topology import Cable, Topology, build_topology
from netlab.validate import check_neighbors, check_routes

LIMITS = {"link-down": 5, "silent-drop": 10}  # seconds without traffic
FAILOVER_WAIT = 30  # keep watching past the limit, so that a slow failover is still measured
RECOVERY_WAIT = 60
POLL = 0.1

HOLD_FAULT = {
    "link-down": "trap 'ip link set {port} up' EXIT; ip link set {port} down && echo ready && read -r _",
    "silent-drop": "trap 'tc qdisc del dev {port} root' EXIT; "
    "tc qdisc add dev {port} root netem loss 100% && echo ready && read -r _",
}
SEND_TRAFFIC = "ping -n -D -i 0.01 {target} & p=$!; trap 'kill $p' EXIT; read -r _"
ANSWERED = re.compile(r"\[(\d+\.\d+)\] \d+ bytes from ")  # not "Destination Unreachable", which also has a time


Traffic = dict[str, Session]  # destination -> the pings sent there


@dataclass(frozen=True)
class Step:
    title: str
    passed: bool
    detail: str
    seconds: float | None = None
    gaps: dict[str, float] = field(default_factory=dict)  # destination -> longest time without an answer


def run_fault(lab: Lab, live: LiveLab, kind: str, branch: str) -> list[Step]:
    topology = build_topology(lab)
    branches = sorted({link.b for link in lab.wan_links})
    if branch not in branches:
        raise LabError(f"unknown branch {branch}; choose from {', '.join(branches)}")
    cable, near = _primary(topology, branch)
    far = cable.b if near == cable.a else cable.a
    source, server = _traffic_ends(topology, near[0], far[0])
    # Both, because the default route can move later than the routes to other sites.
    targets = {"HQ": server, "the internet": str(lab.internet.address)}

    require_running(lab.name, live)
    if left := leftovers(topology, live):
        raise LabError(f"an earlier fault is still in place ({'; '.join(left)}); run: bash scripts/lab.sh fault clear")
    if problems := _problems(topology, live):
        raise LabError(f"the lab isn't healthy, so a fault would prove nothing: {problems[0]}")

    traffic: Traffic = {}
    faults: list[Session] = []
    try:
        for name, target in targets.items():
            traffic[name] = live.start(source, SEND_TRAFFIC.format(target=target))
        for name, session in traffic.items():
            if not _wait(lambda session=session: len(_answers(session)) >= 5, 5):
                raise LabError(f"no traffic from {source} to {name}: {(session.lines or ['no output'])[-1]}")
        try:
            began = time.time()
            # Unplugging one end cuts both. Dropping packets needs both ends, one for each direction.
            for router, port in [near] if kind == "link-down" else [near, far]:
                faults.append(live.start(router, HOLD_FAULT[kind].format(port=port)))
            for fault in faults:
                if not _wait(lambda fault=fault: "ready" in fault.lines, 5):
                    raise LabError(f"couldn't start the fault: {(fault.lines or ['no output'])[-1]}")
            without_link = replace(topology, cables=tuple(c for c in topology.cables if c != cable))
            moved = _failover(without_link, live, traffic, began, LIMITS[kind])
        finally:
            released = time.time()  # before the cleanup, which takes a moment to confirm
            forced = _release(topology, live, faults)
        removed = Step(
            "the fault was removed", True, f"had to be removed directly: {'; '.join(forced)}" if forced else ""
        )
        return [moved, removed, _recovery(topology, live, traffic, released)]
    finally:
        for session in traffic.values():
            with suppress(Exception):  # it ends by itself when this program does
                session.stop()


def leftovers(topology: Topology, live: LiveLab) -> list[str]:
    return [f"{router} {port} {what}" for router, port, what, _ in _leftovers(topology, live)]


def clear(topology: Topology, live: LiveLab) -> list[str]:
    """Remove every fault from every WAN port. Returns what was found."""
    found = leftovers(topology, live)
    for router, _, _, fix in _leftovers(topology, live):
        live.run(router, *fix)
    if left := leftovers(topology, live):
        raise LabError(f"couldn't remove the fault: {'; '.join(left)}")
    return found


def report(steps: list[Step]) -> bool:
    for step in steps:
        print(f"{'PASS' if step.passed else 'FAIL'}  {step.title}{f': {step.detail}' if step.detail else ''}")
    return all(step.passed for step in steps)


def _failover(topology: Topology, live: LiveLab, traffic: Traffic, began: float, limit: float) -> Step:
    title = "traffic moved to the backup link"
    moved = _wait(lambda: _settled(topology, live, traffic), FAILOVER_WAIT)
    if not moved:
        gaps = _gaps(traffic, began, time.time())  # still waiting for an answer, or for the routes
        problem = (_problems(topology, live, neighbors=False) or ["the routes moved, but not all traffic did"])[0]
        return Step(title, False, f"not after {FAILOVER_WAIT} s (limit {limit} s): {problem}", max(gaps.values()), gaps)
    gaps = _gaps(traffic, began)
    worst = max(gaps.values())
    lost = ", ".join(f"{gap:.2f} s to {name}" for name, gap in gaps.items())
    return Step(title, worst <= limit, f"without traffic for {lost} (limit {limit} s)", worst, gaps)


def _recovery(topology: Topology, live: LiveLab, traffic: Traffic, released: float) -> Step:
    title = "traffic returned to the primary link"
    returned = _wait(lambda: _settled(topology, live, traffic, neighbors=True), RECOVERY_WAIT)
    if not returned:
        problem = (_problems(topology, live) or ["the routes returned, but not all traffic did"])[0]
        return Step(
            title, False, f"not after {RECOVERY_WAIT} s: {problem}", None, _gaps(traffic, released, time.time())
        )
    took = time.time() - released
    gaps = _gaps(traffic, released)
    return Step(title, True, f"back after {took:.2f} s, longest gap {max(gaps.values()):.2f} s", took, gaps)


def _settled(topology: Topology, live: LiveLab, traffic: Traffic, neighbors: bool = False) -> bool:
    """True once the routes are right and every destination has answered since then."""
    if _problems(topology, live, neighbors):
        return False
    checked = time.time()
    return _wait(lambda: all(any(t > checked for t in _answers(s)) for s in traffic.values()), 1)


def _problems(topology: Topology, live: LiveLab, neighbors: bool = True) -> list[str]:
    checks = [check_neighbors(topology, live)] if neighbors else []
    return [problem for check in [*checks, check_routes(topology, live)] for problem in check.problems]


def _answers(traffic: Session) -> list[float]:
    return [float(m[1]) for m in map(ANSWERED.match, list(traffic.lines)) if m]


def _gaps(traffic: Traffic, since: float, until: float | None = None) -> dict[str, float]:
    end = [] if until is None else [until]
    return {name: _longest_gap(_answers(session) + end, since) for name, session in traffic.items()}


def _longest_gap(answers: list[float], since: float) -> float:
    """The longest wait between two answers, counting from the last one before `since`."""
    before = [t for t in answers if t <= since]
    times = before[-1:] + [t for t in answers if t > since]
    return max((b - a for a, b in pairwise(times)), default=0.0)


def _wait(done: Callable[[], bool], seconds: float) -> bool:
    end = time.time() + seconds
    while not done():
        if time.time() >= end:
            return False
        time.sleep(POLL)
    return True


def _release(topology: Topology, live: LiveLab, faults: list[Session]) -> list[str]:
    for fault in faults:
        with suppress(Exception):  # one failure must not keep the others in place; clear() checks the result
            fault.stop()
    return clear(topology, live)


def _leftovers(topology: Topology, live: LiveLab) -> list[tuple[str, str, str, tuple[str, ...]]]:
    found = []
    for router, ports in expected_neighbors(topology).items():
        links = read_json(live.run(router, "ip", "-j", "link", "show"), list)
        up = {link["ifname"] for link in links if "UP" in link["flags"]}
        queues = read_json(live.run(router, "tc", "-j", "qdisc", "show"), list)
        dropping = {queue["dev"] for queue in queues if queue["kind"] == "netem"}
        for port in ports:
            if port not in up:
                found.append((router, port, "is down", ("ip", "link", "set", port, "up")))
            if port in dropping:
                found.append((router, port, "is dropping packets", ("tc", "qdisc", "del", "dev", port, "root")))
    return found


def _primary(topology: Topology, branch: str) -> tuple[Cable, tuple[str, str]]:
    """The branch's cheapest WAN cable, and the branch's end of it."""
    cost = {(n.name, p.name): p.cost for n in topology.of_kind("router") if n.site == branch for p in n.ports if p.cost}
    near = min(cost, key=cost.__getitem__)
    return next(c for c in topology.cables if near in (c.a, c.b)), near


def _traffic_ends(topology: Topology, near_router: str, far_router: str) -> tuple[str, str]:
    site = {n.name: n.site for n in topology.nodes}
    hosts = [n for n in topology.of_kind("host") if not n.isolated]
    source = next(h for h in hosts if h.site == site[near_router])
    target = [h for h in hosts if h.site == site[far_router]][-1]
    return source.name, bare(target.ports[0].address)
