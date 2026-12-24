"""Break every control of the running lab, one at a time, and confirm that `netlab validate` notices.

Run it with: bash scripts/lab.sh break-test
Each break is held by a script that undoes it when its input closes, so it is undone even if this test is killed.
"""

import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from netlab.inventory import load_inventory  # noqa: E402
from netlab.live import DockerLab, LabError, ScriptSession  # noqa: E402
from netlab.topology import build_topology  # noqa: E402
from netlab.validate import check_neighbors, check_routes, validate  # noqa: E402

THIS_COMPUTER = ""  # instead of a node

RUNNING = "every node is running"
NEIGHBORS = "every OSPF neighbor is full"
ROUTES = "routes use the primary WAN links"
INTERFACES = "nodes have only their own interfaces and addresses"
FIREWALL = "the firewall has exactly the expected rules"
VLANS = "switch ports carry only their own VLANs"
OSPF = "OSPF runs only on authenticated WAN links"
GATEWAY = "every host reaches its gateway"
TRUSTED = "staff and servers reach each other at every site"
INTERNET = "every host reaches the simulated internet"
GUEST_TO_TRUSTED = "guests can't reach staff or servers at any site"
GUEST_TO_ROUTERS = "guests can't reach any other router address"
TO_GUEST = "staff and servers can't open connections to guests"
ONLY_PINGS = "only pings reach guest gateways and the internet"


@dataclass(frozen=True)
class Break:
    title: str
    noticed_by: set[str]  # these checks must fail
    changes: list[tuple[str, str, str]]  # node, command, command that undoes it
    settle: float = 0  # seconds until the network has reacted


def ospf(port: str, *commands: str) -> str:
    return " ".join(["vtysh -c 'conf t'", f"-c 'interface {port}'", *(f"-c '{c}'" for c in commands)])


def firewall(title: str, noticed_by: set[str], command: str, router: str = "b1-r1") -> Break:
    return Break(
        f"firewall: {title}", {FIREWALL, *noticed_by}, [(router, f"iptables {command}", "sh /netlab/firewall.sh")]
    )


RELOAD = "vtysh -b"  # reads the generated config again
WRONG_KEY = ospf("eth3", "no ip ospf message-digest-key 1", "ip ospf message-digest-key 1 md5 wrong")
NO_KEY = ospf("eth3", "no ip ospf message-digest-key 1")

BREAKS = [
    Break("a switch is frozen", {RUNNING},
          [(THIS_COMPUTER, "docker pause clab-netlab-b1-sw1", "docker unpause clab-netlab-b1-sw1")]),
    Break("a primary WAN link is down", {NEIGHBORS, ROUTES, INTERFACES},
          [("b1-r1", "ip link set eth2 down", "ip link set eth2 up")], settle=2),
    Break("a primary WAN link costs more than the backup", {ROUTES},
          [("b1-r1", ospf("eth2", "ip ospf cost 200"), RELOAD)], settle=3),
    Break("HQ stops announcing the way to the internet", {ROUTES, INTERNET},
          [("hq-r1", "vtysh -c 'conf t' -c 'router ospf' -c 'no default-information originate'", RELOAD)], settle=3),
    Break("the simulated internet is gone", {INTERFACES, INTERNET},
          [("hq-r1", "ip addr del 203.0.113.1/32 dev internet0", "ip addr add 203.0.113.1/32 dev internet0")]),
    Break("a router doesn't forward", {TRUSTED},
          [("b1-r1", "sysctl -qw net.ipv4.ip_forward=0", "sysctl -qw net.ipv4.ip_forward=1")]),
    Break("a WAN link has the wrong OSPF key", {NEIGHBORS},
          [("b1-r1", WRONG_KEY, f"{NO_KEY}; {RELOAD}")], settle=6),
    Break("a WAN link has no OSPF authentication at either end", {OSPF},
          [("b1-r1", ospf("eth3", "no ip ospf authentication"), RELOAD),
           ("hq-r1", ospf("eth3", "no ip ospf authentication"), RELOAD)], settle=6),
    Break("a router talks OSPF to guests", {OSPF},
          [("b1-r1", ospf("eth1.30", "no ip ospf passive"), RELOAD)]),
    firewall("replies to the router aren't recognized", set(), "-D INPUT 1"),
    firewall("guests can't ping their gateway", {GATEWAY}, "-D INPUT 2"),
    firewall("guests can use the router", {GUEST_TO_ROUTERS, ONLY_PINGS}, "-D INPUT 3"),
    firewall("replies to guests aren't recognized", {INTERNET}, "-D FORWARD 1"),
    firewall("anyone can connect to guests", {TO_GUEST}, "-D FORWARD 2"),
    firewall("guests can reach internal networks", {GUEST_TO_TRUSTED, GUEST_TO_ROUTERS}, "-D FORWARD 3"),
    firewall("the internet doesn't answer pings", {INTERNET}, "-D INPUT 2", "hq-r1"),
    firewall("the internet answers more than pings", {ONLY_PINGS}, "-D INPUT 3", "hq-r1"),
    firewall("guests can use SSH on one server", set(),
             "-I FORWARD 1 -i eth1.30 -d 10.1.20.10 -p tcp --dport 22 -j ACCEPT"),
    firewall("guests are matched by an address they could fake", set(),
             "-R FORWARD 3 -s 10.2.30.10 -d 10.0.0.0/8 -j DROP"),
    Break("a guest port is in the staff VLAN", {VLANS, GATEWAY},
          [("b1-sw1", "bridge vlan del dev eth4 vid 30 && bridge vlan add dev eth4 vid 10 pvid untagged",
            "bridge vlan del dev eth4 vid 10; bridge vlan add dev eth4 vid 30 pvid untagged")]),
    Break("a guest port also carries the staff VLAN", {VLANS},
          [("b1-sw1", "bridge vlan add dev eth4 vid 10", "bridge vlan del dev eth4 vid 10")]),
    Break("a switch ignores VLANs", {VLANS, GATEWAY},
          [("b1-sw1", "ip link set br0 type bridge vlan_filtering 0", "ip link set br0 type bridge vlan_filtering 1")]),
    Break("a node is also on a management network", {INTERFACES},
          [("b1-guest1", "ip link add eth0 type dummy && ip addr add 172.20.20.5/24 dev eth0 && ip link set eth0 up",
            "ip link del eth0")]),
    Break("a guest has IPv6, which the firewall doesn't cover", {INTERFACES},
          [("b1-guest1", "sysctl -qw net.ipv6.conf.eth1.disable_ipv6=0",
            "sysctl -qw net.ipv6.conf.eth1.disable_ipv6=1")],
          settle=2),
]  # fmt: skip


def hold(live: DockerLab, node: str, command: str, undo: str):
    script = f"trap '{quoted(undo)}' EXIT; {command} >/dev/null && echo ready && read -r _"
    return ScriptSession(["sh", "-c", script]) if node == THIS_COMPUTER else live.start(node, script)


def quoted(command: str) -> str:
    return command.replace("'", "'\\''")


def wait(done, seconds: float) -> bool:
    end = time.time() + seconds
    while not done():
        if time.time() > end:
            return False
        time.sleep(0.1)
    return True


def main() -> int:
    lab = load_inventory(ROOT / "inventory" / "lab.yml")
    topology, live = build_topology(lab), DockerLab(lab.name)
    chosen = [b for b in BREAKS if not sys.argv[1:] or any(word in b.title for word in sys.argv[1:])]

    def failures() -> dict[str, list[str]]:
        return {check.title: check.problems for check in validate(lab, live) if not check.passed}

    healthy = validate(lab, live)
    if bad := [check.title for check in healthy if not check.passed]:
        raise LabError(f"the lab isn't healthy, so breaking it would prove nothing: {bad}")
    if unknown := {title for b in BREAKS for title in b.noticed_by} - {check.title for check in healthy}:
        raise LabError(f"these checks don't exist: {unknown}")

    missed = 0
    for b in chosen:
        held = []
        try:
            for change in b.changes:
                held.append(hold(live, *change))
            for session in held:
                if not wait(lambda session=session: "ready" in session.lines, 10):
                    raise LabError(f"couldn't break this: {b.title}: {session.lines}")
            time.sleep(b.settle)
            failed = failures()
        finally:
            for session in held:
                session.stop()
        noticed = bool(failed) and b.noticed_by <= set(failed)
        missed += not noticed
        print(f"{'PASS' if noticed else 'FAIL'}  {b.title}")
        for title, problems in failed.items():
            print(f"      noticed by: {title} ({problems[0]})")
        for title in b.noticed_by - set(failed):
            print(f"      MISSED by: {title}")
        if not failed:
            print("      MISSED: every check passed")
        sys.stdout.flush()
        if not wait(lambda: check_neighbors(topology, live).passed and check_routes(topology, live).passed, 30):
            raise LabError(f"the lab didn't recover after: {b.title}")

    left = failures()
    print(f"\n{len(chosen) - missed} of {len(chosen)} breaks noticed")
    print(f"Still broken: {left}" if left else "The lab is healthy again")
    return 1 if missed or left else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LabError as error:
        print(f"break-test: {error}", file=sys.stderr)
        sys.exit(2)
