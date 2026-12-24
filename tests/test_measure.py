import pytest
from fakes import LAB

import netlab.__main__
import netlab.measure
from netlab.__main__ import main
from netlab.fault import Step
from netlab.live import LabError
from netlab.measure import Sample, measure, read_csv, summary, write_csv


def steps(failover=0.5, internet=1.5, recovery=2.0, lost=0.1, passed=True):
    return [
        Step("moved", passed, "", internet, {"HQ": failover, "the internet": internet}),
        Step("removed", True, ""),
        Step("returned", recovery is not None, "", recovery, {"HQ": 0.0, "the internet": lost}),
    ]


def test_every_fault_runs_on_every_branch_in_turn(monkeypatch):
    seen = []
    monkeypatch.setattr(
        netlab.measure, "run_fault", lambda lab, live, kind, branch: seen.append((branch, kind)) or steps()
    )
    samples = list(measure(LAB, None, 2))
    one_round = [("b1", "link-down"), ("b1", "silent-drop"), ("b2", "link-down"), ("b2", "silent-drop")]
    assert seen == one_round * 2
    assert [s.run for s in samples] == [1] * 4 + [2] * 4
    assert samples[0] == Sample(1, "b1", "link-down", True, 0.5, 1.5, 2.0, 0.1)


def test_summary_shows_the_spread_and_counts_failures():
    samples = [Sample(n, "b1", "link-down", n != 3, t, t + 1, 2.0, 0.0) for n, t in enumerate([0.1, 0.3, 9.0], start=1)]
    row = summary(samples).splitlines()[-1]
    times = "0.30 (0.10 to 9.00) | 1.30 (1.10 to 10.00) | 2.00 (2.00 to 2.00)"
    assert row == f"| b1 | link-down | 2 of 3 | {times} | 0.00 |"


def test_a_run_that_never_recovered_is_not_hidden():
    samples = [
        Sample(1, "b1", "link-down", True, 0.1, 1.1, 2.0, 0.0),
        Sample(2, "b1", "link-down", False, 0.1, 1.1, None, 0.0),
    ]
    assert "| 1 of 2 |" in summary(samples)
    assert "2.00 (2.00 to never)" in summary(samples)


def test_csv_keeps_every_run(tmp_path):
    samples = [
        Sample(1, "b1", "link-down", True, 0.123, 1.1, 2.0, 0.0),
        Sample(2, "b2", "silent-drop", False, 3.5, 4.5, None, 0.0),
    ]
    write_csv(tmp_path / "new" / "raw.csv", samples)
    assert read_csv(tmp_path / "new" / "raw.csv") == samples
    assert b"\r" not in (tmp_path / "new" / "raw.csv").read_bytes()


@pytest.mark.parametrize(("passed", "code"), [(True, 0), (False, 1)])
def test_cli(monkeypatch, tmp_path, capsys, passed, code):
    monkeypatch.setattr(netlab.measure, "run_fault", lambda *a: steps(passed=passed))
    monkeypatch.setattr(netlab.__main__, "DockerLab", lambda name: None)
    assert main(["measure", "--runs", "1", "--csv", str(tmp_path / "raw.csv")]) == code
    assert "| b2 | silent-drop |" in capsys.readouterr().out
    assert len(read_csv(tmp_path / "raw.csv")) == 4


def test_cli_keeps_finished_runs_if_the_lab_breaks(monkeypatch, tmp_path):
    results = iter([steps(), steps()])

    def run(*_):
        try:
            return next(results)
        except StopIteration:
            raise LabError("the lab isn't healthy") from None

    monkeypatch.setattr(netlab.measure, "run_fault", run)
    monkeypatch.setattr(netlab.__main__, "DockerLab", lambda name: None)
    assert main(["measure", "--runs", "3", "--csv", str(tmp_path / "raw.csv")]) == 2
    assert len(read_csv(tmp_path / "raw.csv")) == 2


@pytest.mark.parametrize("runs", ["0", "-1", "x"])
def test_cli_rejects_a_bad_number_of_runs(runs):
    with pytest.raises(SystemExit):
        main(["measure", "--runs", runs])
