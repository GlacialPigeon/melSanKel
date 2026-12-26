"""Silence the messages of melSanKel for a while (5.2): `/mute 2h`, `/mute 2h all`, `/mute off`.

One small file in `_lab/`; every message melSanKel sends (checks, backup, bot) asks `blocks()` first, so it holds
for both channels. Critical messages are still sent, unless the person said `all`. What What's Up Docker and
Uptime Kuma send on their own is not touched by this: they are separate programs with their own channels.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

import file_owner

FILE = '_lab/notify-mute.json'
MIN_SECONDS = 60
MAX_SECONDS = 24 * 3600
UNITS = {'m': 60, 'h': 3600}
DURATION = re.compile(r'(\d{1,4})\s*([mh])')


class MuteError(ValueError):
    """The text says why the time is not accepted."""


def parse_duration(text: str) -> int:
    """`30m`, `2h`, `1h30m` to seconds, between one minute and 24 hours."""
    text = (text or '').strip().lower()
    if not text:
        raise MuteError('Say for how long, for example: /mute_2h')
    total, position = 0, 0
    for match in DURATION.finditer(text):
        if text[position:match.start()].strip():
            break
        total += int(match.group(1)) * UNITS[match.group(2)]
        position = match.end()
    if position != len(text) or total == 0:
        raise MuteError('Use minutes and hours, for example: /mute_30m, /mute_2h or /mute_1h30m')
    if total < MIN_SECONDS or total > MAX_SECONDS:
        raise MuteError('The time is from 1 minute to 24 hours.')
    return total


def _path(root) -> Path:
    return Path(root) / FILE


def read(root) -> dict | None:
    """{'until': epoch, 'all': bool} or None. A damaged file means no mute: messages are never lost to a broken file."""
    try:
        data = json.loads(_path(root).read_text())
        until = float(data['until'])
        return {'until': until, 'all': bool(data.get('all'))}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def active(root, now=None) -> dict | None:
    now = time.time() if now is None else now
    state = read(root)
    return state if state and state['until'] > now else None


def start(root, seconds: int, everything: bool = False, now=None) -> dict:
    now = time.time() if now is None else now
    state = {'until': now + seconds, 'all': bool(everything)}
    target = _path(root)
    fd, temporary = tempfile.mkstemp(prefix='.' + target.name + '-', dir=target.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(state, stream)
            stream.write('\n')
        os.chmod(temporary, 0o600)
        file_owner.as_folder(temporary, target)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return state


def stop(root) -> None:
    _path(root).unlink(missing_ok=True)


def blocks(root, level: str, now=None) -> bool:
    """True when a message of this level must not be sent now."""
    state = active(root, now)
    if not state:
        return False
    return state['all'] or level != 'critical'


def describe(state: dict | None, now=None) -> str:
    if not state:
        return 'Messages are not muted.'
    now = time.time() if now is None else now
    left = max(0, int(state['until'] - now))
    hours, minutes = divmod(left // 60, 60)
    span = (f'{hours} h ' if hours else '') + f'{minutes} min'
    return f'Muted for {span.strip()} more' + (' (critical messages too).' if state['all'] else ' (critical messages still come).')
