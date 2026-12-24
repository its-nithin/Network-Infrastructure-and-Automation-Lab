"""Run the generated setup scripts in throwaway Linux namespaces, without Docker or root.

Usage: python3 tests/smoke_netns.py [RENDERED_FOLDER]   (default: build)

This checks VLANs, inter-VLAN routing and WAN cabling. It doesn't check
Containerlab, the images, OSPF or the firewall.
"""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from netlab.inventory import load_inventory  # noqa: E402
from netlab.topology import build_topology  # noqa: E402

INSIDE = "NETLAB_SMOKE_INSIDE"


def run(*command: str) -> None:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        sys.exit(f"FAILED: {' '.join(command)}\n{result.stdout}{result.stderr}")


def pings(source: str, target: str) -> bool:
    command = ["ip", "netns", "exec", source, "ping", "-n", "-c", "2", "-i", "0.2", "-W", "1", target]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode not in (0, 1):  # 1 means no reply; anything else is a broken test
        # "Network is unreachable" is also a real answer to "can it get there?"
        if "unreachable" not in result.stderr.lower():
            sys.exit(f"ping could not run on {source}: {result.stderr}")
    return result.returncode == 0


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


def check(title: str, pairs: list[tuple[str, str]], expected: bool) -> bool:
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda pair: pings(*pair), pairs))
    wrong = [pair for pair, result in zip(pairs, results) if result != expected]
    print(f"{'FAIL' if wrong or not pairs else 'PASS'}  {title} ({len(pairs) - len(wrong)}/{len(pairs)})")
    for source, target in wrong:
        print(f"      {source} -> {target}: expected {'a reply' if expected else 'no reply'}")
    return bool(pairs) and not wrong


def main() -> int:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build").resolve()
    if INSIDE not in os.environ:
        os.environ[INSIDE] = "1"
        # A private user, network and mount namespace: nothing here touches the real system.
        os.execvp("unshare", ["unshare", "-Urnm", sys.executable, __file__, str(folder)])

    topology = build_topology(load_inventory(ROOT / "inventory" / "lab.yml"))
    build(folder)

    hosts = [n for n in topology.nodes if n.kind == "host"]
    routers = [n for n in topology.nodes if n.kind == "router"]
    ip_of = {n.name: n.ports[0].address.split("/")[0] for n in hosts}
    between_vlans = [
        (a.name, ip_of[b.name]) for a in hosts for b in hosts if a.site == b.site and a is not b
    ]
    wan_address = {(r.name, p.name): p.address.split("/")[0] for r in routers for p in r.ports if p.address}
    wan = [(c.a[0], wan_address[c.b]) for c in topology.cables if c.a in wan_address]

    results = [
        check("every host reaches its gateway", [(h.name, h.gateway) for h in hosts], True),
        check("VLANs reach each other through the router", between_vlans, True),
        check("every WAN link answers", wan, True),
    ]

    # Hosts in different subnets can't talk without a router whatever the switch does.
    # So put them all in one subnet, where only the switch's VLANs keep them apart.
    shared = {h.name: f"192.0.2.{number}" for number, h in enumerate(hosts, start=1)}
    for name, address in shared.items():
        run("ip", "netns", "exec", name, "ip", "addr", "add", f"{address}/24", "dev", "eth1")
    same_subnet = [
        (a.name, shared[b.name]) for a in hosts for b in hosts if a.site == b.site and a is not b
    ]
    results.append(check("the switch keeps VLANs apart", same_subnet, False))

    # Control: the same pings must work once VLAN filtering is off, or the check above proves nothing.
    for switch in (n for n in topology.nodes if n.kind == "switch"):
        run("ip", "netns", "exec", switch.name, "ip", "link", "set", "br0", "type", "bridge",
            "vlan_filtering", "0")  # fmt: skip
        run("ip", "netns", "exec", switch.name, "ip", "link", "set", "eth1", "down")
    for host in hosts:  # forget the lookups that just failed, or the kernel waits before retrying them
        run("ip", "-n", host.name, "neigh", "flush", "dev", "eth1", "nud", "all")
    results.append(check("control: they connect with VLAN filtering off", same_subnet, True))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
