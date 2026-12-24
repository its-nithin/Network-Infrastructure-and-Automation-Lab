"""What a healthy lab looks like: neighbors, routes, settings and who may talk to whom."""

from dataclasses import dataclass
from itertools import product
from math import inf

from netlab.topology import TRUNK, Node, Topology

Pair = tuple[str, str]  # source node, target address


@dataclass(frozen=True)
class TrafficRule:
    title: str
    pairs: tuple[Pair, ...]
    allowed: bool
    tcp: bool = False  # otherwise ping


def expected_neighbors(topology: Topology) -> dict[str, dict[str, str]]:
    """For each router: WAN port -> router ID of the neighbor on that port."""
    router_id = {r.name: bare(r.loopback) for r in topology.of_kind("router")}
    found: dict[str, dict[str, str]] = {name: {} for name in router_id}
    for (router, port), (peer, _) in _wan_ends(topology):
        found[router][port] = router_id[peer]
    return found


def expected_routes(topology: Topology) -> dict[str, dict[str, set[str]]]:
    """For each router: destination -> ports on the cheapest path, written as "ip route" shows them."""
    routers = topology.of_kind("router")
    names = [r.name for r in routers]
    port_cost = {(r.name, p.name): p.cost for r in routers for p in r.ports if p.cost}
    links = [(router, port, peer, port_cost[router, port]) for (router, port), (peer, _) in _wan_ends(topology)]

    distance = {(a, b): 0 if a == b else inf for a, b in product(names, repeat=2)}
    for router, _, peer, cost in links:
        distance[router, peer] = min(distance[router, peer], cost)
    for middle, a, b in product(names, repeat=3):
        distance[a, b] = min(distance[a, b], distance[a, middle] + distance[middle, b])

    routes: dict[str, dict[str, set[str]]] = {}
    for router in names:
        routes[router] = {}
        for target in routers:
            if target.name == router:
                continue
            ports = {
                port
                for source, port, peer, cost in links
                if source == router and cost + distance[peer, target.name] == distance[router, target.name] < inf
            }
            networks = [_network(v.address) for v in target.vlans] + [bare(target.loopback)]
            if target.internet:
                networks.append("default")
            routes[router] |= {network: ports for network in networks}
    return routes


def traffic_rules(topology: Topology) -> list[TrafficRule]:
    hosts, routers = topology.of_kind("host"), topology.of_kind("router")
    guests = [h for h in hosts if h.isolated]
    trusted = [h for h in hosts if not h.isolated]
    address = {h.name: bare(h.ports[0].address) for h in hosts}
    internet = next(bare(r.internet) for r in routers if r.internet)
    router_addresses = [bare(a) for r in routers for a in r.addresses if bare(a) != internet]
    wan_address = {(r.name, p.name): bare(p.address) for r in routers for p in r.ports if p.address}

    def between(sources: list[Node], targets: list[Node]) -> list[Pair]:
        return [(a.name, address[b.name]) for a in sources for b in targets if a is not b]

    rules = [
        ("every host reaches its gateway", [(h.name, h.gateway) for h in hosts], True, False),
        (
            "every WAN link answers",
            [(c.a[0], wan_address[c.b]) for c in topology.cables if c.a in wan_address],
            True,
            False,
        ),
        ("staff and servers reach each other at every site", between(trusted, trusted), True, False),
        ("every host reaches the simulated internet", [(h.name, internet) for h in hosts], True, False),
        # Proves these addresses answer at all, so that "guests can't reach them" means something.
        (
            "staff can reach every router address",
            [(h.name, a) for h in trusted[:1] for a in router_addresses],
            True,
            False,
        ),
        ("staff and servers can use TCP to their gateway", [(h.name, h.gateway) for h in trusted], True, True),
        ("guests can't reach staff or servers at any site", between(guests, trusted), False, False),
        ("guests can't reach guests at other sites", between(guests, guests), False, False),
        (
            "guests can't reach any other router address",
            [(g.name, a) for g in guests for a in router_addresses if a != g.gateway],
            False,
            False,
        ),
        ("staff and servers can't open connections to guests", between(trusted, guests), False, False),
        (
            "only pings reach guest gateways and the internet",
            [(g.name, a) for g in guests for a in (g.gateway, internet)] + [(h.name, internet) for h in trusted],
            False,
            True,
        ),
    ]
    return [TrafficRule(title, tuple(pairs), allowed, tcp) for title, pairs, allowed, tcp in rules if pairs]


def expected_interfaces(node: Node) -> dict[str, set[str]]:
    """Every interface that should be up, with its addresses."""
    found = {"lo": {"127.0.0.1/8"}, **{p.name: {p.address} if p.address else set() for p in node.ports}}
    if node.loopback:
        found["lo"].add(node.loopback)
    found |= {f"{TRUNK}.{v.vlan}": {v.address} for v in node.vlans}
    if node.internet:
        found["internet0"] = {node.internet}
    if node.kind == "switch":
        found["br0"] = set()
    return found


def expected_firewall(router: Node) -> list[str]:
    """The rules as "iptables -S" prints them.

    Written out here instead of read from the template, so that a mistake there is noticed too.
    """
    replies = "-m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT"
    ping = "-p icmp -m icmp --icmp-type 8 -j ACCEPT"
    into, through = [replies], [replies]
    if router.internet:
        address = f"{bare(router.internet)}/32"
        into += [f"-d {address} {ping}", f"-d {address} -j DROP"]
    for vlan in router.vlans:
        if vlan.isolated:
            guest = f"{TRUNK}.{vlan.vlan}"
            into += [f"-d {bare(vlan.address)}/32 -i {guest} {ping}", f"-i {guest} -j DROP"]
            through += [f"-o {guest} -j DROP", f"-d 10.0.0.0/8 -i {guest} -j DROP"]
    policies = [f"-P {chain} ACCEPT" for chain in ("INPUT", "FORWARD", "OUTPUT")]
    return policies + [f"-A INPUT {rule}" for rule in into] + [f"-A FORWARD {rule}" for rule in through]


def expected_vlans(switch: Node) -> dict[str, set[str]]:
    """For each port: the VLANs it carries. A port without a VLAN of its own is the trunk and carries them all."""
    all_vlans = {f"{p.access_vlan} tagged" for p in switch.ports if p.access_vlan}
    return {p.name: {f"{p.access_vlan} untagged"} if p.access_vlan else all_vlans for p in switch.ports}


def bare(address: str) -> str:
    return address.split("/")[0]


def _network(gateway: str) -> str:
    return f"{gateway.rsplit('.', 1)[0]}.0/24"


def _wan_ends(topology: Topology):
    """Every WAN cable, seen from each of its two ends."""
    routers = {r.name for r in topology.of_kind("router")}
    for cable in topology.cables:
        if cable.a[0] in routers and cable.b[0] in routers:
            yield cable.a, cable.b
            yield cable.b, cable.a
