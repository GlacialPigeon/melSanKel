"""The checks of the server (`mlsk watch`) wait while a backup or another change holds the lock. That is no fault of their timer, and
they make up for it as soon as the lock is free, so a long backup leaves the server unwatched no longer than it has to."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

FILE = Path('/run/melsankel-checks-wait')  # empty after every start of the server
LATELY = 20 * 60  # the timer runs every five minutes
SAID = 'they wait while a backup runs'


def note() -> None:
    """The timer ran, and there was no turn for it."""
    try:
        FILE.touch()
        now = time.time()
        os.utime(FILE, (now, now))  # the time of a file system can be a little behind the clock
    except OSError:
        pass  # only the answer of `mlsk status` depends on it


def _last() -> float:
    try:
        return FILE.stat().st_mtime
    except OSError:
        return 0


def waiting(now: float) -> bool:
    return now - _last() <= LATELY


def run_now(since: float, run=subprocess.run) -> None:
    """When the lock is free again: the checks run at once, if they had to wait after `since`."""
    if _last() < since:
        return
    try:
        run(['systemctl', 'start', '--no-block', 'melsankel-watch.service'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass  # the timer comes in a few minutes
