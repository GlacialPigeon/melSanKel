"""Is there a newer release of melSanKel? (7.3)

`mlsk watch` asks the public repository once a day (`git ls-remote --tags`, no clone and no account) and tells once per new release:
a message with the way to update. Nothing is downloaded and nothing is changed by this; `mlsk self-update` does the update."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import release

FILE = '_lab/release-check.json'
DAY = 86400.0
RETRY = 3600.0          # a check that could not reach the repository is repeated after an hour


def load(root) -> dict:
    try:
        path = Path(root) / FILE
        if path.is_symlink():
            return {}
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) and isinstance(record.get('time'), (int, float)) else {}


def save(root, record: dict) -> None:
    path = Path(root) / FILE
    fd, temp = tempfile.mkstemp(prefix='.release-check-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump({key: record[key] for key in ('time', 'latest', 'reached') if key in record}, stream, indent=2)
            stream.write('\n')
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def due(record: dict, now: float, days: int) -> bool:
    if days <= 0:
        return False
    if not record:
        return True
    return now - record['time'] >= (days * DAY if record.get('reached', True) else RETRY)


def parse_tags(output: str) -> list:
    """The tag names in the output of `git ls-remote --tags --refs`."""
    return [line.rsplit('refs/tags/', 1)[1].strip() for line in (output or '').splitlines() if 'refs/tags/' in line]


def refresh(root, now: float, ask) -> dict:
    """`ask()` returns the text of `git ls-remote --tags` or None when it did not answer. Saves and returns the record."""
    previous = load(root)
    output = ask()
    if output is None:
        record = {'time': now, 'latest': previous.get('latest'), 'reached': False}
    else:
        record = {'time': now, 'latest': release.newest(parse_tags(output)), 'reached': True}
    save(root, record)
    return record


def newer(record: dict, current: str = release.VERSION):
    """The tag of a release above `current`, or None."""
    latest = record.get('latest') if record else None
    return release.newest([latest], after=current) if latest else None


def message(tag: str, current: str = release.VERSION) -> str:
    note = '' if release.is_compatible_series(tag) else ', a test release'
    return f'melSanKel {tag.lstrip("v")} is available{note}. You have {current}.\nWhat is new: {release.REPOSITORY}/releases/tag/{tag}\nUpdate on the server: mlsk self-update'
