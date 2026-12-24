import copy
from pathlib import Path

import pytest
import yaml

from netlab.inventory import InventoryError, load_inventory, parse_inventory

INVENTORY = Path(__file__).parents[1] / "inventory" / "lab.yml"


@pytest.fixture
def data():
    return copy.deepcopy(yaml.safe_load(INVENTORY.read_text(encoding="utf-8")))


def test_shipped_inventory_loads():
    lab = load_inventory(INVENTORY)
    assert [s.name for s in lab.sites] == ["hq", "b1", "b2"]
    assert [(v.name, v.id) for v in lab.vlans] == [("staff", 10), ("servers", 20), ("guest", 30)]
    assert [v.name for v in lab.vlans if v.isolated] == ["guest"]
    assert [w.cost for w in lab.wan_links] == [10, 100, 10, 100]


def set_in(*path_and_value):
    *path, key, value = path_and_value

    def change(data):
        for step in path:
            data = data[step]
        data[key] = value

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.pop("sites"), "missing key"),
        (set_in("sties", []), "unknown key"),
        (lambda d: d["vlans"][0].pop("host"), "missing key"),
        (set_in("vlans", 2, "isolated", "yes please"), "true or false"),
        (set_in("vlans", 0, "id", True), "whole number"),
        (set_in("vlans", 0, "id", 255), "between 1 and 254"),
        (set_in("sites", 0, "id", 254), "between 1 and 253"),
        (set_in("vlans", 1, "id", 10), "duplicate VLAN id"),
        (set_in("sites", 1, "id", 1), "duplicate site id"),
        (set_in("sites", 1, "name", "hq"), "duplicate site name"),
        (set_in("vlans", 0, "host", "r1"), "duplicate node role"),
        (set_in("vlans", 0, "host", "x;reboot"), "lowercase letters and digits"),
        (set_in("wan_links", 0, "b", "b9"), "unknown site"),
        (set_in("wan_links", 0, "b", "hq"), "itself"),
        (set_in("wan_links", 0, "role", "spare"), "primary or backup"),
        (set_in("wan_links", 1, "role", "primary"), "one primary and one backup"),
        (set_in("wan_links", 1, "cost", 10), "must cost more"),
        (set_in("wan_links", 0, "subnet", "10.255.0.0/29"), "/30"),
        (set_in("wan_links", 0, "subnet", "10.255.0.1/30"), "not a valid IPv4 subnet"),
        (set_in("wan_links", 0, "subnet", "10.1.10.0/30"), "overlaps"),
        (set_in("internet", "site", "b9"), "unknown site"),
        (set_in("internet", "address", "10.1.10.7"), "overlaps"),
        (set_in("sites", []), "at least one"),
        (set_in("wan_links", None), "must be a list"),
    ],
)
def test_bad_inventory_is_rejected(data, change, message):
    change(data)
    with pytest.raises(InventoryError, match=message):
        parse_inventory(data)


@pytest.mark.parametrize("text", ["", "- just\n- a list\n", "name: [unclosed\n"])
def test_unusable_file_is_rejected(tmp_path, text):
    path = tmp_path / "lab.yml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(InventoryError):
        load_inventory(path)


def test_missing_file_is_rejected(tmp_path):
    with pytest.raises(InventoryError, match="cannot read"):
        load_inventory(tmp_path / "nope.yml")
