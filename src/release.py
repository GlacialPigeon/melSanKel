"""The version of melSanKel (7.1).

Until 1.0.0 the numbers are 0.x test releases and nothing is compatible with an earlier one (D18). From 1.0.0 on
they are semantic: MAJOR.MINOR.PATCH, and every stored format has a number of its own (see formats.py). The git tag of a
release is `v` plus this number. Change it only in the commit that makes a release (docs/release.md)."""
from __future__ import annotations

import re

VERSION = '0.1.0'
REPOSITORY = 'https://github.com/GlacialPigeon/melsankel'
TAG_PREFIX = 'v'
_PATTERN = re.compile(r'^v?(\d+)\.(\d+)\.(\d+)$')


def parse(text: str):
    """(major, minor, patch) of `1.2.3` or `v1.2.3`; None for anything else (a tag such as `v1.2.3-rc1` is not a release)."""
    found = _PATTERN.match((text or '').strip())
    return tuple(int(part) for part in found.groups()) if found else None


def tag(version: str = VERSION) -> str:
    return TAG_PREFIX + version


def is_compatible_series(version: str) -> bool:
    """True from 1.0.0: only then do formats keep working across releases and migrations exist."""
    parsed = parse(version)
    return bool(parsed) and parsed[0] >= 1


def newest(tags, *, after: str | None = None):
    """The highest release among `tags` (None when there is none, or none above `after`)."""
    found = sorted(((parse(item), item) for item in tags if parse(item)), key=lambda pair: pair[0])
    if not found:
        return None
    top = found[-1]
    if after is not None and parse(after) is not None and top[0] <= parse(after):
        return None
    return top[1]
