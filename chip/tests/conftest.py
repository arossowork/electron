import re
import shutil
from pathlib import Path

import pytest
import yaml

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


OPTIONAL_KEYS = ("fpga", "formal", "spice", "thermal")          # chip.yaml keys that switch on optional stages
OPTIONAL_REQ = re.compile(r"^R2\d$")                  # requirements the examples add for those stages (R20 to R29)


def strip_optional(dst: Path) -> None:
    """Remove the optional-stage keys and their requirements, so a test sees the seven core stages."""
    data = yaml.safe_load((dst / "chip.yaml").read_text())
    for k in OPTIONAL_KEYS:
        data.pop(k, None)
    (dst / "chip.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    req = yaml.safe_load((dst / "requirements.yaml").read_text())
    req["requirements"] = [r for r in req["requirements"] if not OPTIONAL_REQ.match(str(r["id"]))]
    (dst / "requirements.yaml").write_text(yaml.safe_dump(req, sort_keys=False))


@pytest.fixture
def example(tmp_path):
    """Copy of an example project in tmp_path, so tests can edit it and build into it. The optional stages (fpga, formal,
    equiv, spice) are stripped unless `optional=True`: most tests are about the seven core stages."""
    def make(name="counter8", optional=False) -> Path:
        dst = tmp_path / name
        shutil.copytree(EXAMPLES / name, dst, ignore=shutil.ignore_patterns("build"))
        if not optional:
            strip_optional(dst)
        return dst
    return make


def edit_yaml(path: Path, fn) -> None:
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))
