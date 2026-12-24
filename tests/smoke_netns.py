"""Run the generated setup scripts in throwaway Linux namespaces, without Docker or root.

Usage: python3 tests/smoke_netns.py [RENDERED_FOLDER]   (default: build)

This checks VLANs, routing between them, WAN cabling and the guest firewall.
Static routes stand in for OSPF. It doesn't check Containerlab, the images or OSPF.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from netlab.expected import traffic_rules  # noqa: E402
from netlab.inventory import Lab, load_inventory  # noqa: E402
from netlab.topology import Topology, build_topology  # noqa: E402

INSIDE = "NETLAB_SMOKE_INSIDE"


def run(*command: str) -> str:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"FAILED: {' '.join(command)}\n{result.stdout}{result.stderr}")
    return result.stdout


def pings(source: str, target: str) -> bool:
    command = ["ip", "netns", "exec", source, "ping", "-n", "-c", "2", "-i", "0.2", "-W", "1", target]
    result = subprocess.run(command, capture_output=True, text=True)
    # 1 means no reply, and "Network is unreachable" is also a real answer. Anything else is a broken test.
    if result.returncode not in (0, 1) and "unreachable" not in result.stderr.lower():
        sys.exit(f"ping could not run on {source}: {result.stderr}")
    return result.returncode == 0


def tcp_answers(source: str, target: str) -> bool:
    """Nothing listens on this port, so a reachable address refuses at once and a blocked one stays silent."""
    code = f"import socket; socket.create_connection(('{target}', 9), timeout=1)"
    result = subprocess.run(["ip", "netns", "exec", source, sys.executable, "-c", code], capture_output=True, text=True)
    if "ConnectionRefusedError" in result.stderr:
        return True
    if "TimeoutError" in result.stderr:
        return False
    sys.exit(f"TCP test from {source} to {target} gave no clear answer: {result.stderr}")


def build(folder: Path) -> None:
    clab = yaml.safe_load((folder / "topology.clab.yml").read_text(encoding="utf-8"))
    run("mount", "-t", "tmpfs", "tmpfs", "/run")
    for name in clab["topology"]["nodes"]:
        run("ip", "netns", "add", name)
    for link in clab["topology"]["links"]:
        (node_a, port_a), (node_b, port_b) = (end.split(":") for end in link["endpoints"])
        run("ip", "link", "add", port_a, "netns", node_a, "type", "veth",
            "peer", "name", port_b, "netns", node_b)  # fmt: skip
    for name in clab["topology"]["nodes"]:
        run("ip", "netns", "exec", name, "sh", str(folder / "nodes" / name / "setup.sh"))


def add_static_routes(lab: Lab) -> None:
    """Build the routes that OSPF should learn when both primary links are up."""
    sites = {s.name: s for s in lab.sites}
    for link in lab.wan_links:
        if link.role != "primary":
            continue
        hub, branch = (str(address) for address in link.subnet.hosts())
        run("ip", "-n", f"{link.b}-r1", "route", "add", "default", "via", hub)
        for network in (f"10.{sites[link.b].id}.0.0/16", f"{sites[link.b].loopback}/32"):
            run("ip", "-n", f"{link.a}-r1", "route", "add", network, "via", branch)


def check(title: str, pairs: Sequence[tuple[str, str]], expected: bool, probe=pings) -> bool:
    with ThreadPoolExecutor(max_workers=24) as pool:
        results = list(pool.map(lambda pair: probe(*pair), pairs))
    wrong = [pair for pair, result in zip(pairs, results, strict=True) if result != expected]
    print(f"{'FAIL' if wrong or not pairs else 'PASS'}  {title} ({len(pairs) - len(wrong)}/{len(pairs)})")
    for source, target in wrong:
        print(f"      {source} -> {target}: expected {'a reply' if expected else 'no reply'}")
    return bool(pairs) and not wrong


def main() -> int:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build").resolve()
    if INSIDE not in os.environ:
        for tool in ("unshare", "ip", "bridge", "ping", "iptables"):
            if not shutil.which(tool):
                sys.exit(f"the smoke test needs {tool}; scripts/setup-wsl.sh installs it")
        os.environ[INSIDE] = "1"
        # A private user, network and mount namespace: nothing here touches the real system.
        os.execvp("unshare", ["unshare", "-Urnm", sys.executable, __file__, str(folder)])

    lab = load_inventory(ROOT / "inventory" / "lab.yml")
    topology = build_topology(lab)
    build(folder)
    add_static_routes(lab)

    results = check_policy(topology, folder) + check_switches(topology)
    return 0 if all(results) else 1


def check_policy(topology: Topology, folder: Path) -> list[bool]:
    routers = [r.name for r in topology.of_kind("router")]

    # Applying the firewall again must not change it.
    before = [run("ip", "netns", "exec", r, "iptables", "-S") for r in routers]
    for router in routers:
        run("ip", "netns", "exec", router, "sh", str(folder / "nodes" / router / "firewall.sh"))
    unchanged = before == [run("ip", "netns", "exec", r, "iptables", "-S") for r in routers]
    print(f"{'PASS' if unchanged else 'FAIL'}  the firewall script can be run twice")

    rules = traffic_rules(topology)
    results = [unchanged]
    results += [check(r.title, r.pairs, r.allowed, tcp_answers if r.tcp else pings) for r in rules]

    # Control: all blocked traffic must work without the firewall, or something else was blocking it.
    for router in routers:
        run("ip", "netns", "exec", router, "iptables", "-F")
    for tcp, probe in ((False, pings), (True, tcp_answers)):
        blocked = [pair for r in rules if not r.allowed and r.tcp == tcp for pair in r.pairs]
        name = "TCP" if tcp else "pings"
        results.append(check(f"control: blocked {name} work without the firewall", blocked, True, probe))
    return results


def check_switches(topology: Topology) -> list[bool]:
    hosts = topology.of_kind("host")
    # Hosts in different subnets can't talk without a router whatever the switch does.
    # So put them all in one subnet, where only the switch's VLANs keep them apart.
    shared = {h.name: f"192.0.2.{number}" for number, h in enumerate(hosts, start=1)}
    for name, address in shared.items():
        run("ip", "netns", "exec", name, "ip", "addr", "add", f"{address}/24", "dev", "eth1")
    same_subnet = [(a.name, shared[b.name]) for a in hosts for b in hosts if a.site == b.site and a is not b]
    results = [check("the switch keeps VLANs apart", same_subnet, False)]

    # Control: the same pings must work once VLAN filtering is off, or the check above proves nothing.
    for switch in topology.of_kind("switch"):
        run("ip", "netns", "exec", switch.name, "ip", "link", "set", "br0", "type", "bridge",
            "vlan_filtering", "0")  # fmt: skip
        run("ip", "netns", "exec", switch.name, "ip", "link", "set", "eth1", "down")
    for host in hosts:  # forget the lookups that just failed, or the kernel waits before retrying them
        run("ip", "-n", host.name, "neigh", "flush", "dev", "eth1", "nud", "all")
    results.append(check("control: they connect with VLAN filtering off", same_subnet, True))
    return results


if __name__ == "__main__":
    sys.exit(main())
