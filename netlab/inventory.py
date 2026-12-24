"""Load the lab inventory and reject anything that can't be built."""

import re
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from itertools import combinations
from pathlib import Path

import yaml

# Names end up in shell scripts and container names, so keep them plain.
NAME = re.compile(r"[a-z][a-z0-9]{0,11}")
ROUTER = "r1"
SWITCH = "sw1"


class InventoryError(ValueError):
    """The inventory is missing, malformed or inconsistent."""


@dataclass(frozen=True)
class Vlan:
    name: str
    id: int
    host: str
    isolated: bool


@dataclass(frozen=True)
class Site:
    name: str
    id: int

    @property
    def loopback(self) -> IPv4Address:
        return IPv4Address(f"10.254.0.{self.id}")

    def subnet(self, vlan: Vlan) -> IPv4Network:
        return IPv4Network(f"10.{self.id}.{vlan.id}.0/24")


@dataclass(frozen=True)
class WanLink:
    a: str
    b: str
    role: str
    cost: int
    subnet: IPv4Network


@dataclass(frozen=True)
class Internet:
    site: str
    address: IPv4Address


@dataclass(frozen=True)
class Lab:
    name: str
    router_image: str
    node_image: str
    vlans: tuple[Vlan, ...]
    sites: tuple[Site, ...]
    wan_links: tuple[WanLink, ...]
    internet: Internet


def load_inventory(path: Path) -> Lab:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise InventoryError(f"cannot read {path}: {error}") from error
    except yaml.YAMLError as error:
        raise InventoryError(f"{path} is not valid YAML: {error}") from error
    return parse_inventory(data)


def parse_inventory(data: object) -> Lab:
    top = _mapping(data, "inventory", {"name", "images", "vlans", "sites", "wan_links", "internet"})
    images = _mapping(top["images"], "images", {"router", "node"})
    internet = _mapping(top["internet"], "internet", {"site", "address"})

    lab = Lab(
        name=_name(top["name"], "name"),
        router_image=_text(images["router"], "images.router"),
        node_image=_text(images["node"], "images.node"),
        vlans=tuple(_vlan(v, f"vlans[{i}]") for i, v in enumerate(_list(top["vlans"], "vlans"))),
        sites=tuple(_site(s, f"sites[{i}]") for i, s in enumerate(_list(top["sites"], "sites"))),
        wan_links=tuple(
            _wan_link(w, f"wan_links[{i}]") for i, w in enumerate(_list(top["wan_links"], "wan_links"))
        ),
        internet=Internet(
            site=_name(internet["site"], "internet.site"),
            address=_address(internet["address"], "internet.address"),
        ),
    )
    _check_unique(lab)
    _check_wan(lab)
    _check_overlaps(lab)
    return lab


def _vlan(value: object, where: str) -> Vlan:
    item = _mapping(value, where, {"name", "id", "host", "isolated"})
    if not isinstance(item["isolated"], bool):
        raise InventoryError(f"{where}.isolated must be true or false")
    return Vlan(
        name=_name(item["name"], f"{where}.name"),
        id=_number(item["id"], f"{where}.id", 1, 254),  # used as the third octet
        host=_name(item["host"], f"{where}.host"),
        isolated=item["isolated"],
    )


def _site(value: object, where: str) -> Site:
    item = _mapping(value, where, {"name", "id"})
    # Used as the second octet; 254 and 255 hold loopbacks and WAN links.
    return Site(name=_name(item["name"], f"{where}.name"), id=_number(item["id"], f"{where}.id", 1, 253))


def _wan_link(value: object, where: str) -> WanLink:
    item = _mapping(value, where, {"a", "b", "role", "cost", "subnet"})
    if item["role"] not in ("primary", "backup"):
        raise InventoryError(f"{where}.role must be primary or backup")
    try:
        subnet = IPv4Network(_text(item["subnet"], f"{where}.subnet"))
    except ValueError as error:
        raise InventoryError(f"{where}.subnet is not a valid IPv4 subnet: {error}") from error
    if subnet.prefixlen != 30:
        raise InventoryError(f"{where}.subnet must be a /30")
    return WanLink(
        a=_name(item["a"], f"{where}.a"),
        b=_name(item["b"], f"{where}.b"),
        role=item["role"],
        cost=_number(item["cost"], f"{where}.cost", 1, 65535),
        subnet=subnet,
    )


def _check_unique(lab: Lab) -> None:
    groups = {
        "VLAN name": [v.name for v in lab.vlans],
        "VLAN id": [v.id for v in lab.vlans],
        "site name": [s.name for s in lab.sites],
        "site id": [s.id for s in lab.sites],
        "node role": [ROUTER, SWITCH, *(v.host for v in lab.vlans)],
    }
    for label, values in groups.items():
        for value in values:
            if values.count(value) > 1:
                raise InventoryError(f"duplicate {label}: {value}")


def _check_wan(lab: Lab) -> None:
    known = {s.name for s in lab.sites}
    for name in [lab.internet.site, *(end for w in lab.wan_links for end in (w.a, w.b))]:
        if name not in known:
            raise InventoryError(f"unknown site: {name}")

    pairs: dict[frozenset[str], list[WanLink]] = {}
    for link in lab.wan_links:
        if link.a == link.b:
            raise InventoryError(f"WAN link connects {link.a} to itself")
        pairs.setdefault(frozenset((link.a, link.b)), []).append(link)
    for pair, links in pairs.items():
        label = " and ".join(sorted(pair))
        if sorted(w.role for w in links) != ["backup", "primary"]:
            raise InventoryError(f"{label} need exactly one primary and one backup link")
        cost = {w.role: w.cost for w in links}
        if cost["backup"] <= cost["primary"]:
            raise InventoryError(f"the backup link between {label} must cost more than the primary")


def _check_overlaps(lab: Lab) -> None:
    networks = [(f"{s.name} {v.name} VLAN", s.subnet(v)) for s in lab.sites for v in lab.vlans]
    networks += [(f"{s.name} loopback", IPv4Network(s.loopback)) for s in lab.sites]
    networks += [(f"{w.a}-{w.b} {w.role} link", w.subnet) for w in lab.wan_links]
    networks.append(("simulated internet", IPv4Network(lab.internet.address)))
    for (name_a, net_a), (name_b, net_b) in combinations(networks, 2):
        if net_a.overlaps(net_b):
            raise InventoryError(f"{name_a} ({net_a}) overlaps {name_b} ({net_b})")


def _mapping(value: object, where: str, keys: set[str]) -> dict:
    if not isinstance(value, dict):
        raise InventoryError(f"{where} must be a mapping")
    if unknown := sorted(str(k) for k in value.keys() - keys):
        raise InventoryError(f"unknown key in {where}: {', '.join(unknown)}")
    if missing := sorted(keys - value.keys()):
        raise InventoryError(f"missing key in {where}: {', '.join(missing)}")
    return value


def _list(value: object, where: str) -> list:
    if not isinstance(value, list):
        raise InventoryError(f"{where} must be a list")
    if not value:
        raise InventoryError(f"{where} needs at least one entry")
    return value


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise InventoryError(f"{where} must be text")
    return value


def _name(value: object, where: str) -> str:
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise InventoryError(
            f"{where} must start with a letter and use at most 12 lowercase letters and digits"
        )
    return value


def _number(value: object, where: str, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise InventoryError(f"{where} must be a whole number")
    if not low <= value <= high:
        raise InventoryError(f"{where} must be between {low} and {high}")
    return value


def _address(value: object, where: str) -> IPv4Address:
    try:
        return IPv4Address(_text(value, where))
    except ValueError as error:
        raise InventoryError(f"{where} is not a valid IPv4 address: {error}") from error
