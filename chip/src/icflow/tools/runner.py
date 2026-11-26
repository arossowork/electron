"""ToolRunner: how a stage runs an external tool. Stages receive a runner; they never start processes themselves.

`DockerRunner` runs the command in the tool image (icflow.settings). `FakeRunner` scripts the answers for tests.
The docker invocation is the one verified against the pinned image: `--skip` first after the image, the host user
id so files written to a mount belong to the user, and the image's banner silenced.
"""

from __future__ import annotations

import os
import subprocess
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, Protocol, runtime_checkable

from .. import settings


class RunResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False


@dataclass(frozen=True)
class Mount:
    host: Path
    container: str
    read_only: bool = False


@runtime_checkable
class ToolRunner(Protocol):
    def run(self, argv: Sequence[str], cwd: str | Path, mounts: Sequence[Mount] = (),
            env: Mapping[str, str] | None = None, timeout: float | None = None) -> RunResult:
        """Run argv with `cwd` as working directory (a path inside the container for DockerRunner)."""
        ...


class ToolUnavailable(RuntimeError):
    pass


class DockerRunner:
    def __init__(self, image: str | None = None, docker: str = "docker"):
        self.image = image or settings.image_ref()
        self.docker = docker

    def command(self, argv: Sequence[str], cwd: str | Path, mounts: Sequence[Mount] = (),
                env: Mapping[str, str] | None = None, name: str | None = None) -> list[str]:
        """The `docker run` command line. `--skip` must be the first argument after the image; there is no
        --entrypoint override."""
        cmd = [self.docker, "run", "--rm", *(["--name", name] if name else []), "--user", f"{os.getuid()}:{os.getgid()}", "-e", "IIC_OSIC_TOOLS_QUIET=1"]
        for m in mounts:
            cmd += ["-v", f"{Path(m.host).resolve()}:{m.container}" + (":ro" if m.read_only else "")]
        for k in sorted(env or {}):
            cmd += ["-e", f"{k}={env[k]}"]
        return [*cmd, "-w", str(cwd), self.image, "--skip", *argv]

    def run(self, argv, cwd, mounts=(), env=None, timeout=None) -> RunResult:
        name = f"icflow-{uuid.uuid4().hex[:12]}"
        try:
            p = subprocess.run(self.command(argv, cwd, mounts, env, name), capture_output=True, text=True,
                               errors="replace", timeout=timeout or settings.DEFAULT_TIMEOUT_S)
        except subprocess.TimeoutExpired as e:
            # Killing the client does not stop the container: kill it by name.
            subprocess.run([self.docker, "kill", name], capture_output=True, check=False)
            return RunResult(124, _text(e.stdout), _text(e.stderr), True)
        except FileNotFoundError as e:
            raise ToolUnavailable(f"cannot start '{self.docker}': {e}") from e
        return RunResult(p.returncode, p.stdout, p.stderr)


def _text(x) -> str:
    return x.decode(errors="replace") if isinstance(x, bytes) else (x or "")


@dataclass(frozen=True)
class Call:
    argv: tuple[str, ...]
    cwd: str
    mounts: tuple[Mount, ...]
    env: tuple[tuple[str, str], ...]
    timeout: float | None


class FakeRunner:
    """Records every call and answers from a script: `on(prefix, result)` matches the longest argv prefix."""

    def __init__(self, default: RunResult = RunResult(0, "", "")):
        self.default = default
        self.calls: list[Call] = []
        self._script: list[tuple[tuple[str, ...], RunResult]] = []

    def on(self, prefix: Sequence[str], result: RunResult) -> FakeRunner:
        self._script.append((tuple(prefix), result))
        return self

    def run(self, argv, cwd, mounts=(), env=None, timeout=None) -> RunResult:
        argv = tuple(argv)
        self.calls.append(Call(argv, str(cwd), tuple(mounts), tuple(sorted((env or {}).items())), timeout))
        hits = [(p, r) for p, r in self._script if argv[:len(p)] == p]
        return max(hits, key=lambda h: len(h[0]))[1] if hits else self.default


class HostRunner:
    """Runs a command on the host (docker itself, for `icflow doctor`). Same interface as ToolRunner."""

    def run(self, argv, cwd=".", mounts=(), env=None, timeout=None) -> RunResult:
        try:
            p = subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, errors="replace",
                               timeout=timeout or 60)
        except subprocess.TimeoutExpired as e:
            return RunResult(124, _text(e.stdout), _text(e.stderr), True)
        except FileNotFoundError as e:
            return RunResult(127, "", str(e))
        return RunResult(p.returncode, p.stdout, p.stderr)
