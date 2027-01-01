"""Rotation of the logs melSanKel writes itself (7.6).

Four files grow without a limit: `_lab/operations.log` (the output of every Compose task), `_lab/unexpected.log`, and in the clone
`install-events.jsonl` and `install-details.log`. Once a file passes the limit it becomes `NAME.1`, the older
copies move up (`.2`, `.3`) and the oldest goes. The rest (the journal of the services, Docker's own logs) is
rotated by systemd and Docker. The host checks call `rotate_all` on every run; looking at four sizes is cheap.
"""
import os
from pathlib import Path

import unexpected

LIMIT_BYTES = 5 * 1024 * 1024
KEEP = 3


def melsankel_logs(root, clone=None):
    """The files this module rotates: the operations log, and the installation logs of the clone."""
    found = [Path(root) / '_lab/operations.log', Path(root) / unexpected.NAME]
    if clone:
        import events
        found.extend([events.events_path(clone), events.details_path(clone)])
    return found


def rotated(path, keep=KEEP):
    """The numbered copies that may exist next to `path`, newest first."""
    path = Path(path)
    return [path.with_name(f'{path.name}.{n}') for n in range(1, keep + 1)]


def rotate(path, limit=LIMIT_BYTES, keep=KEEP):
    """Rotate one file when it is over the limit. True when it was rotated. Never raises, never follows a link."""
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size <= limit:
            return False
        copies = rotated(path, keep)
        for old in copies[::-1]:
            if old.is_symlink():
                old.unlink()
        for index in range(keep - 1, 0, -1):
            source, target = copies[index - 1], copies[index]
            if source.exists():
                os.replace(source, target)
        os.replace(path, copies[0])
        # The next writer creates the file again (0600, with its own owner); keep the rotated one private.
        os.chmod(copies[0], 0o600)
        return True
    except OSError:
        return False


def rotate_all(root, clone=None, limit=LIMIT_BYTES, keep=KEEP):
    """The paths that were rotated."""
    return [path for path in melsankel_logs(root, clone) if rotate(path, limit, keep)]
