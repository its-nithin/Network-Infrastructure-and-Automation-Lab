import json

import pytest
from fakes import LAB, TOPOLOGY, FakeLab

import netlab.__main__
import netlab.fault
from netlab.__main__ import main
from netlab.fault import clear, leftovers, run_fault
from netlab.live import LabError, Reply

PRIMARY_ENDS = {("b1-r1", "eth2"), ("hq-r1", "eth2")}


class FakeSession:
    def __init__(self, lines=(), on_stop=lambda: None):
        self.lines = list(lines)
        self.on_stop = on_stop
        self.stopped = False

    def stop(self):
        if not self.stopped:
            self.stopped = True
            self.on_stop()


class FaultyLab(FakeLab):
    """Simulates b1's primary link: rerouting takes a while after the fault starts, and after it ends."""

    def __init__(self, reroute=1.0, recover=3.0):
        super().__init__()
        self.now = 1000.0
        self.reroute, self.recover = reroute, recover
        self.down, self.netem = set(), set()  # (router, port)
        self.changed_at = None  # when the fault last started or ended
        self.traffic = []
        self.internet_lag = 0.0  # the default route moves this much later
        self.sessions = []
        self.sticky = False  # the fault survives being released
        self.healthy = (self.neighbors, self.routes)

    # --- the clock, which netlab.fault uses in place of the time module
    def time(self):
        return self.now

    def sleep(self, seconds):
        end = self.now + seconds
        while self.now < end - 1e-9:
            self.now += 0.1
            for target, session in self.traffic:
                if not session.stopped and self.traffic_flows(target):
                    session.lines.append(f"[{self.now:.6f}] 64 bytes from {target}: icmp_seq=1 ttl=62 time=0.1 ms")

    # --- the network
    def faulty(self):
        return bool((self.down | self.netem) & PRIMARY_ENDS)

    def on_backup(self):
        if self.changed_at is None:
            return False
        waited = self.now - self.changed_at
        return waited >= self.reroute if self.faulty() else waited < self.recover

    def traffic_flows(self, target):
        lag = self.internet_lag if target == "203.0.113.1" else 0
        return not self.faulty() or self.now - self.changed_at >= self.reroute + lag

    def start(self, node, script):
        if "ping " in script:
            session = FakeSession()
            self.traffic.append((script.split(" &")[0].split()[-1], session))
        else:
            port = "eth2"
            assert port in script
            faults = self.down if "ip link set" in script else self.netem
            assert ("netem loss 100%" in script) == (faults is self.netem)
            faults.add((node, port))
            self.changed_at = self.now
            session = FakeSession(["ready"], lambda: self.release(faults, (node, port)))
        self.sessions.append(session)
        return session

    def release(self, faults, end):
        if not self.sticky:
            faults.discard(end)
            self.changed_at = self.now

    def run(self, node, *command):
        if command[:4] == ("ip", "-j", "link", "show"):
            ports = [p.name for n in TOPOLOGY.nodes if n.name == node for p in n.ports]
            return Reply(
                0, json.dumps([{"ifname": p, "flags": [] if (node, p) in self.down else ["UP"]} for p in ports]), ""
            )
        if command[:3] == ("tc", "-j", "qdisc"):
            return Reply(0, json.dumps([{"kind": "netem", "dev": p} for n, p in self.netem if n == node]), "")
        if command[:3] == ("ip", "link", "set"):
            self.down.discard((node, command[3]))
            return Reply(0, "", "")
        if command[:3] == ("tc", "qdisc", "del"):
            self.netem.discard((node, command[4]))
            return Reply(0, "", "")
        self.neighbors, self.routes = self.healthy
        if self.on_backup():
            self.routes = json.loads(json.dumps(self.routes))
            for route in self.routes["b1-r1"]:
                route["dev"] = "eth3"
            for route in self.routes["hq-r1"]:
                if route["dst"].startswith("10.2.") or route["dst"] == "10.254.0.2":
                    route["dev"] = "eth3"
        return super().run(node, *command)


@pytest.fixture
def live(monkeypatch):
    fake = FaultyLab()
    monkeypatch.setattr(netlab.fault, "time", fake)
    return fake


def failed(steps):
    return [step.title for step in steps if not step.passed]


@pytest.mark.parametrize("kind", ["link-down", "silent-drop"])
def test_traffic_moves_and_returns(live, kind):
    steps = run_fault(LAB, live, kind, "b1")
    assert failed(steps) == []
    assert not live.down and not live.netem
    assert all(session.stopped for session in live.sessions)
    moved = next(s for s in steps if "moved to the backup" in s.title)
    assert 1.0 <= moved.seconds <= 1.3


def test_a_cut_affects_one_end_and_a_silent_drop_affects_both(live, monkeypatch):
    seen = []
    original = live.start
    monkeypatch.setattr(live, "start", lambda node, script: seen.append((node, script)) or original(node, script))
    run_fault(LAB, live, "link-down", "b1")
    run_fault(LAB, live, "silent-drop", "b1")
    assert [node for node, script in seen if "ping " not in script] == ["b1-r1", "b1-r1", "hq-r1"]


def test_slow_failover_fails_but_is_still_measured_and_cleaned_up(live):
    live.reroute = 7.0
    steps = run_fault(LAB, live, "link-down", "b1")
    assert failed(steps) == ["traffic moved to the backup link"]
    assert "limit 5" in next(s for s in steps if not s.passed).detail
    assert not live.down


def test_silent_drop_is_allowed_more_time(live):
    live.reroute = 7.0
    assert failed(run_fault(LAB, live, "silent-drop", "b1")) == []


def test_failover_that_never_happens_is_cleaned_up(live):
    live.reroute = 10_000
    steps = run_fault(LAB, live, "link-down", "b1")
    assert "traffic moved to the backup link" in failed(steps)
    assert not live.down
    assert "the fault was removed" not in failed(steps)


def test_lab_that_does_not_recover_is_reported(live):
    live.recover = 10_000
    assert failed(run_fault(LAB, live, "link-down", "b1")) == ["traffic returned to the primary link"]


@pytest.mark.parametrize("error", [KeyboardInterrupt, RuntimeError])
def test_interruption_still_cleans_up(live, error):
    def interrupted(seconds):
        if live.faulty():
            raise error
        FaultyLab.sleep(live, seconds)

    live.sleep = interrupted
    with pytest.raises(error):
        run_fault(LAB, live, "silent-drop", "b1")
    assert not live.netem
    assert all(session.stopped for session in live.sessions)


def test_fault_that_survives_release_is_removed_directly(live):
    live.sticky = True
    steps = run_fault(LAB, live, "silent-drop", "b1")
    assert not live.netem
    assert "the fault was removed" not in failed(steps)


def test_refuses_to_start_on_an_unhealthy_lab(live):
    live.neighbors["b2-r1"]["neighbors"].clear()
    with pytest.raises(LabError, match="isn't healthy"):
        run_fault(LAB, live, "link-down", "b1")
    assert live.sessions == []


def test_refuses_to_start_with_a_leftover_fault(live):
    live.netem.add(("b2-r1", "eth3"))
    with pytest.raises(LabError, match="fault clear"):
        run_fault(LAB, live, "link-down", "b1")
    assert live.netem == {("b2-r1", "eth3")}


@pytest.mark.parametrize("branch", ["hq", "b9"])
def test_unknown_branch_is_rejected(live, branch):
    with pytest.raises(LabError, match="choose from b1, b2"):
        run_fault(LAB, live, "link-down", branch)


def test_clear_removes_every_leftover(live):
    live.netem.add(("b2-r1", "eth3"))
    live.down.add(("hq-r1", "eth4"))
    assert sorted(leftovers(TOPOLOGY, live)) == ["b2-r1 eth3 is dropping packets", "hq-r1 eth4 is down"]
    clear(TOPOLOGY, live)
    assert leftovers(TOPOLOGY, live) == []


def test_cli(live, monkeypatch, capsys):
    monkeypatch.setattr(netlab.__main__, "DockerLab", lambda name: live)
    assert main(["fault", "link-down", "--branch", "b1"]) == 0
    assert "limit 5 s" in capsys.readouterr().out
    live.reroute, live.changed_at = 7.0, None
    assert main(["fault", "link-down", "--branch", "b1"]) == 1
    assert main(["fault", "link-down", "--branch", "hq"]) == 2
    assert main(["fault", "clear"]) == 0
    with pytest.raises(SystemExit):
        main(["fault", "link-down"])  # which branch?


def test_errors_from_unreachable_networks_are_not_answers():
    traffic = FakeSession(
        [
            "PING 10.1.20.10 (10.1.20.10) 56(84) bytes of data.",
            "[100.5] 64 bytes from 10.1.20.10: icmp_seq=1 ttl=62 time=0.1 ms",
            "[101.5] From 10.2.10.1 icmp_seq=2 Destination Net Unreachable",
        ]
    )
    assert netlab.fault._answers(traffic) == [100.5]


def test_the_gap_starts_at_the_last_answer_before_the_fault():
    assert netlab.fault._longest_gap([1.0, 9.0, 9.1, 11.6, 11.7], since=9.5) == pytest.approx(2.5)


def test_a_second_end_that_fails_still_releases_the_first(live, monkeypatch):
    original = live.start

    def start(node, script):
        if node == "hq-r1":
            raise LabError("docker went away")
        return original(node, script)

    monkeypatch.setattr(live, "start", start)
    with pytest.raises(LabError, match="went away"):
        run_fault(LAB, live, "silent-drop", "b1")
    assert not live.netem
    assert all(session.stopped for session in live.sessions)


def test_recovery_time_includes_the_cleanup_check(live, monkeypatch):
    original = live.run

    def slow(node, *command):
        if command[0] == "tc":
            live.now += 0.3
        return original(node, *command)

    monkeypatch.setattr(live, "run", slow)
    returned = run_fault(LAB, live, "link-down", "b1")[-1]
    assert 3.0 <= returned.seconds <= 3.6


def test_slower_internet_failover_decides_the_result(live):
    live.internet_lag = 1.0
    moved = run_fault(LAB, live, "link-down", "b1")[0]
    assert moved.passed
    assert moved.gaps["HQ"] == pytest.approx(1.1, abs=0.15)
    assert moved.gaps["the internet"] == moved.seconds == pytest.approx(2.1, abs=0.15)
    live.internet_lag = 6.0
    assert failed(run_fault(LAB, live, "link-down", "b1")) == ["traffic moved to the backup link"]
