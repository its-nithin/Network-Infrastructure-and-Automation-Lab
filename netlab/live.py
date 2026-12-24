"""Run commands inside the containers of a deployed lab."""

import json
import subprocess
from dataclasses import dataclass
from threading import Thread
from typing import Protocol


class LabError(RuntimeError):
    """The lab couldn't be checked at all."""


class ProbeError(LabError):
    """One test couldn't run, which is not the same as traffic being blocked."""


@dataclass(frozen=True)
class Reply:
    code: int
    out: str
    err: str


class Session(Protocol):
    """A script that keeps running inside a node until it is stopped."""

    lines: list[str]

    def stop(self) -> None: ...


class LiveLab(Protocol):
    def node_states(self) -> dict[str, str]: ...
    def run(self, node: str, *command: str) -> Reply: ...
    def start(self, node: str, script: str) -> Session: ...


class DockerLab:
    def __init__(self, name: str):
        self.name = name
        self.prefix = f"clab-{name}-"

    def node_states(self) -> dict[str, str]:
        reply = self._docker(
            "ps", "-a", "--filter", f"label=containerlab={self.name}", "--format", "{{.Names}} {{.State}}"
        )
        if reply.code:
            raise LabError(f"can't list containers: {reply.err.strip()}")
        rows = (line.split() for line in reply.out.splitlines())
        return {name.removeprefix(self.prefix): state for name, state in rows}

    def run(self, node: str, *command: str) -> Reply:
        return self._docker("exec", self.prefix + node, *command)

    def start(self, node: str, script: str) -> Session:
        return ScriptSession(["docker", "exec", "-i", self.prefix + node, "sh", "-c", script])

    @staticmethod
    def _docker(*arguments: str) -> Reply:
        try:
            done = subprocess.run(["docker", *arguments], capture_output=True, text=True, timeout=20)
        except FileNotFoundError as error:
            raise LabError("docker isn't installed here; run this in Ubuntu") from error
        except subprocess.TimeoutExpired:
            return Reply(-1, "", "timed out")
        return Reply(done.returncode, done.stdout, done.stderr)


class ScriptSession:
    """The script must end when its input closes. That happens even if this program is killed."""

    def __init__(self, command: list[str]):
        self.lines: list[str] = []
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,  # Ctrl+C must reach only this program, so that it can clean up in order
        )
        self._reader = Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for line in self._process.stdout:
            self.lines.append(line.rstrip())

    def stop(self) -> None:
        self._process.stdin.close()
        try:
            self._process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._reader.join(timeout=5)


def require_running(name: str, live: LiveLab) -> dict[str, str]:
    states = live.node_states()
    if not states:
        raise LabError(f"the {name} lab isn't running here; start it in Ubuntu with: bash scripts/lab.sh deploy")
    return states


def read_json(reply: Reply, kind: type):
    if reply.code:
        raise ProbeError(reason(reply))
    try:
        data = json.loads(reply.out)
    except ValueError as error:
        raise ProbeError("the output isn't JSON") from error
    if not isinstance(data, kind):
        raise ProbeError("the output has an unexpected shape")
    return data


def reason(reply: Reply) -> str:
    return (reply.err.strip() or reply.out.strip() or f"exit code {reply.code}").splitlines()[0]
