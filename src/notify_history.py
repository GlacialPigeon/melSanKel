"""A short history of what melSanKel sent (5.1 `/history`): the last 200 messages, none older than 90 days.

One line per message and channel in `_lab/notify-history.jsonl`: time, level, channel, result and the title. The body is
left out: it can hold details that do not belong in a file that the bot also shows. Secrets are removed from the title.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import file_owner
import redact

FILE = '_lab/notify-history.jsonl'
KEEP = 200
DAYS = 90
TITLE = 120


def _path(root) -> Path:
    return Path(root) / FILE


def _read_all(root) -> list[dict]:
    """OSError when there is a history that cannot be read: it must not be taken for an empty one and written over."""
    try:
        lines = _path(root).read_text().splitlines()
    except FileNotFoundError:
        return []
    found = []
    for line in lines:
        try:
            item = json.loads(line)
            if isinstance(item, dict) and isinstance(item.get('time'), (int, float)):
                found.append(item)
        except ValueError:
            continue  # a half-written line is skipped, not fatal
    return found


def record(root, level: str, channel: str, result: str, title: str, now=None) -> None:
    """Add one line. Never raises: the history must not stop a message."""
    try:
        now = time.time() if now is None else now
        item = {'time': round(now), 'level': level, 'channel': channel, 'result': result,
                'title': redact.redact_secrets(str(title))[:TITLE]}
        target = _path(root)
        items = [i for i in _read_all(root) if now - i['time'] <= DAYS * 86400][-(KEEP * 2 - 1):]
        items.append(item)
        if len(items) > KEEP * 2:
            items = items[-KEEP:]
        text = ''.join(json.dumps(i, ensure_ascii=False) + '\n' for i in items)
        temporary = target.with_name('.' + target.name + '.tmp')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as stream:
            stream.write(text)
        file_owner.as_folder(temporary, target)
        os.replace(temporary, target)
    except (OSError, ValueError):
        pass


def read(root, now=None) -> list[dict]:
    """The newest first: at most 200, none older than 90 days."""
    now = time.time() if now is None else now
    try:
        items = [i for i in _read_all(root) if now - i['time'] <= DAYS * 86400]
    except OSError:
        return []
    return list(reversed(items[-KEEP:]))
