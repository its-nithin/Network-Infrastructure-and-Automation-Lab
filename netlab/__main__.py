"""Command line: python -m netlab render, validate, fault or measure"""

import argparse
import sys
from pathlib import Path

from netlab import fault, measure, validate
from netlab.inventory import InventoryError, Lab, load_inventory
from netlab.keys import KeyFileError, load_or_create_key
from netlab.live import DockerLab, LabError, LiveLab
from netlab.render import RenderError, render
from netlab.topology import build_topology

ROOT = Path(__file__).parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="netlab", description="Generate and check the network lab.")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("render", help="write the topology and node setup scripts")
    command.add_argument("--inventory", type=Path, default=ROOT / "inventory" / "lab.yml")
    command.add_argument("--out", type=Path, default=ROOT / "build")
    command.add_argument(
        "--ospf-key-file",
        type=Path,
        default=ROOT / "secrets" / "ospf.key",
        help="created with a random key if it doesn't exist",
    )
    command = commands.add_parser(
        "validate",
        help="check the running lab",
        description="Check the running lab. Exits with 0 if all checks pass, 1 if any fail, 2 if it couldn't check.",
    )
    command.add_argument(
        "--wait", type=float, default=0, metavar="SECONDS", help="first wait up to this long for OSPF, after a deploy"
    )
    command.add_argument("--inventory", type=Path, default=ROOT / "inventory" / "lab.yml")
    command = commands.add_parser(
        "fault",
        help="break a primary WAN link and check failover",
        description="Break a branch's primary WAN link, check that traffic moves to the backup and back, "
        "and always remove the fault. Exits with 0 if it does, 1 if not, 2 if it couldn't check.",
    )
    command.add_argument("kind", choices=[*fault.LIMITS, "clear"], help="clear removes a fault that was left behind")
    command.add_argument("--branch", help="for example b1")
    command.add_argument("--inventory", type=Path, default=ROOT / "inventory" / "lab.yml")
    command = commands.add_parser(
        "measure",
        help="time failover and recovery",
        description="Repeat every fault on the primary link of every branch, one at a time, and summarize the times. "
        "Exits like fault. Needs about 10 seconds for each fault.",
    )
    command.add_argument(
        "--runs", type=_at_least_one, default=10, help="runs of each fault on each branch (default: 10)"
    )
    command.add_argument("--csv", type=Path, help="also save the time of every run to this file")
    command.add_argument("--inventory", type=Path, default=ROOT / "inventory" / "lab.yml")
    args = parser.parse_args(argv)
    if args.command == "fault" and args.kind != "clear" and not args.branch:
        parser.error("which branch? For example: --branch b1")

    if args.command != "render":
        try:
            lab = load_inventory(args.inventory)
            return 0 if _check(args, lab, DockerLab(lab.name)) else 1
        except (InventoryError, LabError) as error:
            print(f"netlab: {error}", file=sys.stderr)
            return 2
        except KeyboardInterrupt:
            print("netlab: stopped early", file=sys.stderr)
            return 130

    try:
        lab = load_inventory(args.inventory)
        written = render(lab, args.out, load_or_create_key(args.ospf_key_file))
    except (InventoryError, KeyFileError, RenderError, OSError) as error:
        print(f"netlab: {error}", file=sys.stderr)
        return 1
    nodes = sum(path.name == "setup.sh" for path in written)
    print(f"Wrote {nodes} nodes and the topology to {args.out}")
    return 0


def _check(args: argparse.Namespace, lab: Lab, live: LiveLab) -> bool:
    if args.command == "validate":
        return validate.report(validate.validate(lab, live, args.wait))
    if args.command == "fault" and args.kind == "clear":
        found = fault.clear(build_topology(lab), live)
        print("\n".join(f"Removed: {item}" for item in found) or "No faults to remove")
        return True
    if args.command == "measure":
        return _measure(args, lab, live)
    print(f"Testing {args.kind} on the primary link of {args.branch}. This can take a minute.", flush=True)
    return fault.report(fault.run_fault(lab, live, args.kind, args.branch))


def _measure(args: argparse.Namespace, lab: Lab, live: LiveLab) -> bool:
    samples: list[measure.Sample] = []
    try:
        for s in measure.measure(lab, live, args.runs):
            samples.append(s)
            recovery = "never" if s.recovery is None else f"{s.recovery:.2f} s"
            result = "PASS" if s.passed else "FAIL"
            failover = f"{s.failover_hq:.2f} s to HQ, {s.failover_internet:.2f} s to the internet"
            print(f"{result}  run {s.run} {s.branch} {s.fault}: failover {failover}, recovery {recovery}", flush=True)
    finally:  # keep the finished runs even if the lab breaks or the user stops early
        if samples:
            print(f"\n{measure.summary(samples)}")
            if args.csv:
                measure.write_csv(args.csv, samples)
    return all(s.passed for s in samples)


def _at_least_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


if __name__ == "__main__":
    sys.exit(main())
