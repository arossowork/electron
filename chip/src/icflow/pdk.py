"""PDK lookups. The numbers live in `settings.PDKS`."""

from __future__ import annotations

import re

from . import settings

PDK_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def default_cell_library(pdk: str) -> str | None:
    """The standard-cell library of a PDK when chip.yaml names none (for example after `--pdk`)."""
    info = settings.PDKS.get(pdk)
    return info.cell_library if info else None
