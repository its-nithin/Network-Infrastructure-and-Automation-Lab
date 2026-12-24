"""Repeat every WAN fault on every branch and summarize the times."""

import csv
from collections.abc import Iterator
from dataclasses import astuple, dataclass, fields
from math import inf
from pathlib import Path
from statistics import median

from netlab.fault import LIMITS, run_fault
from netlab.inventory import Lab
from netlab.live import LiveLab

HEADER = """\
| Branch | Fault | Passed | Failover to HQ, s | Failover to the internet, s | Recovery, s | Longest gap in recovery, s |
|---|---|---|---|---|---|---|"""


@dataclass(frozen=True)
class Sample:
    run: int
    branch: str
    fault: str
    passed: bool
    failover_hq: float  # seconds without traffic after the fault
    failover_internet: float
    recovery: float | None  # seconds from the repair until traffic is back on the primary; None if it never was
    recovery_gap: float  # longest time without traffic during that


def measure(lab: Lab, live: LiveLab, runs: int) -> Iterator[Sample]:
    # Take turns, so that a slow spell on the computer doesn't land on one combination only.
    for run in range(1, runs + 1):
        for branch in sorted({link.b for link in lab.wan_links}):
            for kind in LIMITS:
                steps = run_fault(lab, live, kind, branch)
                moved, returned = steps[0], steps[-1]
                passed = all(step.passed for step in steps)
                yield Sample(
                    run, branch, kind, passed, moved.gaps["HQ"], moved.gaps["the internet"],
                    returned.seconds, max(returned.gaps.values()),
                )  # fmt: skip


def summary(samples: list[Sample]) -> str:
    """A Markdown table with the median and range of each combination."""
    rows = [HEADER]
    for branch, kind in dict.fromkeys((s.branch, s.fault) for s in samples):
        group = [s for s in samples if (s.branch, s.fault) == (branch, kind)]
        passed = f"{sum(s.passed for s in group)} of {len(group)}"
        times = [
            _spread([getattr(s, name) for s in group]) for name in ("failover_hq", "failover_internet", "recovery")
        ]
        gap = max(s.recovery_gap for s in group)
        rows.append(f"| {' | '.join([branch, kind, passed, *times, _seconds(gap)])} |")
    return "\n".join(rows)


def write_csv(path: Path, samples: list[Sample]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(field.name for field in fields(Sample))
        writer.writerows([round(v, 3) if isinstance(v, float) else v for v in astuple(s)] for s in samples)


def read_csv(path: Path) -> list[Sample]:
    def number(text: str) -> float | None:
        return float(text) if text else None

    with path.open(encoding="utf-8", newline="") as file:
        return [
            Sample(
                int(r["run"]), r["branch"], r["fault"], r["passed"] == "True",
                float(r["failover_hq"]), float(r["failover_internet"]), number(r["recovery"]), float(r["recovery_gap"]),
            )
            for r in csv.DictReader(file)
        ]  # fmt: skip


def _spread(values: list[float | None]) -> str:
    known = [v for v in values if v is not None]
    worst = max(inf if v is None else v for v in values)
    if not known:
        return "never"
    return f"{_seconds(median(known))} ({_seconds(min(known))} to {_seconds(worst)})"


def _seconds(value: float) -> str:
    return "never" if value == inf else f"{value:.2f}"
