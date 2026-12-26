"""Migrations of stored formats (7.2).

`MIGRATIONS[(key, from_number)]` is a function `migrate(root)` that turns one stored format from `from_number` into
`from_number + 1`. A step of one number at a time keeps every migration small. There is none yet: until 1.0.0 nothing is
compatible (D18). From 1.0.0 every change of a format number adds the step here in the same commit; a test fails when
a number goes up without one."""
from __future__ import annotations

from pathlib import Path

MIGRATIONS: dict = {}


def missing(disk: dict, target: dict, available=None) -> list:
    """The steps that are needed to bring the stored formats (`disk`) to the numbers of the target release and are not there.

    Returns [(key, from_number, to_number)]. A stored number above the target is also reported (a downgrade has no migration)."""
    available = MIGRATIONS if available is None else available
    gaps = []
    for key, wanted in sorted(target.items()):
        have = disk.get(key)
        if have is None or have == wanted:
            continue
        if have > wanted:
            gaps.append((key, have, wanted))
            continue
        for number in range(have, wanted):
            if (key, number) not in available:
                gaps.append((key, number, number + 1))
    return gaps


def run(root, disk: dict, target: dict, available=None) -> list:
    """Run every needed step in order. Returns [(key, from, to)] that were done; raises RuntimeError when one is missing."""
    available = MIGRATIONS if available is None else available
    gaps = missing(disk, target, available)
    if gaps:
        raise RuntimeError('No migration for ' + ', '.join(f'{key} {a} to {b}' for key, a, b in gaps) + '.')
    done = []
    for key, wanted in sorted(target.items()):
        have = disk.get(key)
        if have is None or have == wanted:
            continue
        for number in range(have, wanted):
            available[(key, number)](Path(root))
            done.append((key, number, number + 1))
    return done
