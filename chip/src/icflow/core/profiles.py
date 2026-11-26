"""Target profiles: a named set of checks, constraints and outputs (`target: {profile: ...}` in chip.yaml).

A profile is data plus hooks. The core flow knows nothing about any one profile; it calls these hooks:

- `check(project, target)`: extra `icflow check` rules (list of Issue).
- `fixes_die`: the profile sets the die size itself, so `die:` must be absent from chip.yaml.
- `config(project, target)`: LibreLane variables laid over the generic config, and read-only mounts the tools need.
- `stage_checks[stage](project, target, build_dir)`: named checks run after a LibreLane stage passed (for example
  `synth`, `signoff`); each returns CheckResult rows. Any failed row fails the stage.
- `outputs(project, target, build_dir)`: extra files written in the `gds` stage.

The profile packages live in `icflow.profiles` (above this module, they use the tool layer), so the registry loads
them on first use.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .model import Issue, Project, Target


@dataclass(frozen=True)
class CheckResult:
    """One named check of a profile: it passed or it did not, and says why in one line."""
    name: str
    passed: bool
    message: str

    def as_dict(self) -> dict:
        return {"passed": self.passed, "message": self.message}


@dataclass(frozen=True)
class ProfileConfig:
    """What a profile adds to the LibreLane run: `variables` override the generic config, `mounts` are
    (host path, container path) pairs mounted read-only in every tool call."""
    variables: dict = field(default_factory=dict)
    mounts: tuple[tuple[Path, str], ...] = ()


@dataclass(frozen=True)
class ProfileOutputs:
    """What the profile wrote in the gds stage: artifact paths (relative to the build directory) and a dict that
    goes under `profile` in the manifest."""
    artifacts: list[str] = field(default_factory=list)
    manifest: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Profile:
    name: str
    description: str
    options: tuple[str, ...]                                    # chip.yaml target keys besides `profile`
    check: Callable[[Project, Target], list[Issue]]
    fixes_die: bool = False
    config: Callable[[Project, Target], ProfileConfig] | None = None
    stage_checks: Mapping[str, Callable[[Project, Target, Path], list[CheckResult]]] = field(default_factory=dict)
    outputs: Callable[[Project, Target, Path], ProfileOutputs] | None = None


def _builtin() -> dict[str, Profile]:
    from ..profiles.tinytapeout import PROFILE as tinytapeout
    return {tinytapeout.name: tinytapeout}


class _Registry(Mapping[str, Profile]):
    """The known profiles, loaded on first use."""

    def __init__(self, loader: Callable[[], dict[str, Profile]]) -> None:
        self._loader = loader
        self._data: dict[str, Profile] | None = None

    def _get(self) -> dict[str, Profile]:
        if self._data is None:
            self._data = self._loader()
        return self._data

    def __getitem__(self, k: str) -> Profile:
        return self._get()[k]

    def __iter__(self) -> Iterator[str]:
        return iter(self._get())

    def __len__(self) -> int:
        return len(self._get())


PROFILES: Mapping[str, Profile] = _Registry(_builtin)


def profile_names() -> list[str]:
    return sorted(PROFILES)


def profile_of(project: Project) -> tuple[Profile, Target] | None:
    """The profile and target of a project, None without `target`."""
    if project.target is None:
        return None
    return PROFILES[project.target.profile], project.target

