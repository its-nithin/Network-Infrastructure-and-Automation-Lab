"""Work out every node, port, address and cable from the inventory."""

from dataclasses import dataclass

from netlab.inventory import ROUTER, SWITCH, Lab, Site

TRUNK = "eth1"  # both ends of the router-to-switch cable


@dataclass(frozen=True)
class Port:
    name: str
    address: str | None = None
    access_vlan: int | None = None
    cost: int | None = None  # OSPF cost, on WAN links only
    note: str = ""


@dataclass(frozen=True)
class SubInterface:
    vlan: int
    address: str
    note: str
    isolated: bool


@dataclass(frozen=True)
class Node:
    name: str
    site: str
    kind: str  # router, switch or host
    ports: tuple[Port, ...]
    gateway: str | None = None
    loopback: str | None = None
    vlans: tuple[SubInterface, ...] = ()
    internet: str | None = None
    isolated: bool = False  # hosts on a guest VLAN

    @property
    def addresses(self) -> tuple[str, ...]:
        found = [self.loopback, *(v.address for v in self.vlans), *(p.address for p in self.ports), self.internet]
        return tuple(a for a in found if a)


@dataclass(frozen=True)
class Cable:
    a: tuple[str, str]
    b: tuple[str, str]


@dataclass(frozen=True)
class Topology:
    nodes: tuple[Node, ...]
    cables: tuple[Cable, ...]

    def of_kind(self, kind: str) -> list[Node]:
        return [n for n in self.nodes if n.kind == kind]


def build_topology(lab: Lab) -> Topology:
    wan_ports: dict[str, list[Port]] = {s.name: [] for s in lab.sites}
    wan_cables = []
    for link in lab.wan_links:
        ends = []
        for site, peer, address in zip((link.a, link.b), (link.b, link.a), link.subnet.hosts(), strict=True):
            port = Port(
                name=f"eth{len(wan_ports[site]) + 2}",
                address=f"{address}/{link.subnet.prefixlen}",
                note=f"{link.role} WAN link to {peer}",
                cost=link.cost,
            )
            wan_ports[site].append(port)
            ends.append((f"{site}-{ROUTER}", port.name))
        wan_cables.append(Cable(*ends))

    nodes: list[Node] = []
    cables: list[Cable] = []
    for site in lab.sites:
        nodes += _site_nodes(lab, site, wan_ports[site.name])
        switch = f"{site.name}-{SWITCH}"
        cables.append(Cable((f"{site.name}-{ROUTER}", TRUNK), (switch, TRUNK)))
        for number, vlan in enumerate(lab.vlans, start=2):
            cables.append(Cable((switch, f"eth{number}"), (f"{site.name}-{vlan.host}", "eth1")))
    return Topology(tuple(nodes), tuple(cables + wan_cables))


def _site_nodes(lab: Lab, site: Site, wan_ports: list[Port]) -> list[Node]:
    # The router takes the first address in each subnet and the host takes .10.
    router = Node(
        name=f"{site.name}-{ROUTER}",
        site=site.name,
        kind="router",
        ports=(Port(TRUNK, note="trunk to switch"), *wan_ports),
        loopback=f"{site.loopback}/32",
        vlans=tuple(SubInterface(v.id, f"{site.subnet(v)[1]}/24", v.name, v.isolated) for v in lab.vlans),
        internet=f"{lab.internet.address}/32" if lab.internet.site == site.name else None,
    )
    switch = Node(
        name=f"{site.name}-{SWITCH}",
        site=site.name,
        kind="switch",
        ports=(
            Port(TRUNK, note="trunk to router"),
            *(Port(f"eth{n}", access_vlan=v.id, note=v.name) for n, v in enumerate(lab.vlans, start=2)),
        ),
    )
    hosts = [
        Node(
            name=f"{site.name}-{v.host}",
            site=site.name,
            kind="host",
            ports=(Port("eth1", address=f"{site.subnet(v)[10]}/24", note=v.name),),
            gateway=str(site.subnet(v)[1]),
            isolated=v.isolated,
        )
        for v in lab.vlans
    ]
    return [router, switch, *hosts]
