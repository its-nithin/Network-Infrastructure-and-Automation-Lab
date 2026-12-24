from pathlib import Path

import pytest
import yaml

from netlab.__main__ import main
from netlab.inventory import load_inventory
from netlab.render import RenderError, render

INVENTORY = Path(__file__).parents[1] / "inventory" / "lab.yml"
KEY = "test-key-only"


@pytest.fixture
def lab():
    return load_inventory(INVENTORY)


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_writes_topology_and_one_script_per_node(lab, tmp_path):
    render(lab, tmp_path, KEY)
    clab = yaml.safe_load((tmp_path / "topology.clab.yml").read_text(encoding="utf-8"))
    nodes = clab["topology"]["nodes"]
    assert clab["name"] == "netlab"
    assert len(nodes) == 15
    assert len(clab["topology"]["links"]) == 16
    assert {p.parent.name for p in tmp_path.glob("nodes/*/setup.sh")} == set(nodes)
    for name, node in nodes.items():
        assert node["binds"] == [f"nodes/{name}:/netlab:ro"]


def test_no_node_joins_a_management_network(lab, tmp_path):
    render(lab, tmp_path, KEY)
    clab = yaml.safe_load((tmp_path / "topology.clab.yml").read_text(encoding="utf-8"))
    assert {n["network-mode"] for n in clab["topology"]["nodes"].values()} == {"none"}


def test_lab_does_not_use_containerlabs_shared_network(lab, tmp_path):
    render(lab, tmp_path, KEY)
    clab = yaml.safe_load((tmp_path / "topology.clab.yml").read_text(encoding="utf-8"))
    assert clab["mgmt"] == {"network": "netlab-unused", "ipv4-subnet": "172.30.30.0/28", "external-access": False}


def test_every_script_disables_ipv6_and_stops_on_error(lab, tmp_path):
    render(lab, tmp_path, KEY)
    for script in tmp_path.glob("nodes/*/setup.sh"):
        text = script.read_text(encoding="utf-8")
        assert text.startswith("#!/bin/sh\n")
        assert "\nset -eu\n" in text
        assert "net.ipv6.conf.all.disable_ipv6=1" in text
        assert "net.ipv6.conf.default.disable_ipv6=1" in text


def test_output_is_repeatable_with_unix_line_endings(lab, tmp_path):
    render(lab, tmp_path / "one", KEY)
    render(lab, tmp_path / "two", KEY)
    render(lab, tmp_path / "two", KEY)
    first = snapshot(tmp_path / "one")
    assert first == snapshot(tmp_path / "two")
    assert not [name for name, content in first.items() if b"\r" in content]


def test_nodes_removed_from_the_inventory_are_cleaned_up(lab, tmp_path):
    render(lab, tmp_path, KEY)
    stale = tmp_path / "nodes" / "old-r1"
    stale.mkdir()
    (stale / "setup.sh").write_text("old", encoding="utf-8")
    render(lab, tmp_path, KEY)
    assert not stale.exists()


def test_refuses_a_folder_it_did_not_create(lab, tmp_path):
    keep = tmp_path / "nodes" / "notes.txt"
    keep.parent.mkdir()
    keep.write_text("mine", encoding="utf-8")
    with pytest.raises(RenderError, match="not created by netlab"):
        render(lab, tmp_path, KEY)
    assert keep.read_text(encoding="utf-8") == "mine"


def test_cli_reports_problems_without_a_traceback(tmp_path, capsys):
    assert main(["render", "--inventory", str(tmp_path / "nope.yml"), "--out", str(tmp_path)]) == 1
    assert "cannot read" in capsys.readouterr().err


def test_cli_reports_an_unusable_key(tmp_path, capsys):
    key_file = tmp_path / "ospf.key"
    key_file.write_text("far too long to be a key", encoding="utf-8")
    assert main(["render", "--out", str(tmp_path / "build"), "--ospf-key-file", str(key_file)]) == 1
    assert "1 to 16" in capsys.readouterr().err


def test_cli_renders(tmp_path, capsys):
    assert main(["render", "--out", str(tmp_path / "build"), "--ospf-key-file", str(tmp_path / "ospf.key")]) == 0
    assert "15 nodes" in capsys.readouterr().out
