"""Command line: python -m netlab render"""

import argparse
import sys
from pathlib import Path

from netlab.inventory import InventoryError, load_inventory
from netlab.render import RenderError, render

ROOT = Path(__file__).parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="netlab", description="Generate the network lab.")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("render", help="write the topology and node setup scripts")
    command.add_argument("--inventory", type=Path, default=ROOT / "inventory" / "lab.yml")
    command.add_argument("--out", type=Path, default=ROOT / "build")
    args = parser.parse_args(argv)

    try:
        written = render(load_inventory(args.inventory), args.out)
    except (InventoryError, RenderError, OSError) as error:
        print(f"netlab: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {len(written) - 1} nodes and the topology to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
