#!/usr/bin/env python3
"""The notice that What's Up Docker updated itself (44.3, point 4).

WUD replaces its own container with a helper (`wud-self-update`), so it may not be able to send its own notice.
Whoever notices first sends it: the Telegram bot that started the update, or `mlsk watch` when the update was
started with the button RUN in the WUD page. The last known version and the last helper are kept in
`_lab/wud-selfupdate.json`, so the notice is sent once.

`evaluate` is pure: it gets the saved record, the version WUD reports now (None when it does not answer) and the
helper container (None, or `(id, running)`), and returns the new record and the message to send, if any.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

FILE = '_lab/wud-selfupdate.json'
HELPER = 'wud-self-update'


def load(root) -> dict:
    try:
        data = json.loads((Path(root) / FILE).read_text())
        return {'version': data.get('version'), 'helper': data.get('helper')}
    except (OSError, ValueError, AttributeError):
        return {'version': None, 'helper': None}


def save(root, record) -> None:
    target = Path(root) / FILE
    temporary = target.with_name('.' + target.name + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, 'w') as stream:
        json.dump(record, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)


def updated(old, new):
    return {'level': 'info', 'title': "What's Up Docker was updated", 'body': f'{old} → {new}'}


def failed(version):
    return {'level': 'warning', 'title': "What's Up Docker was not updated", 'body': f'The update failed, {version} runs again.\nSee why: docker logs ' + HELPER}


def evaluate(record, version, helper):
    """(new record, message or None). Nothing is decided while WUD does not answer or the helper still runs."""
    record = dict(record)
    if version is None:
        return record, None
    if record.get('version') is None:  # first sight: remember, say nothing about what happened before
        record.update(version=version, helper=helper[0] if helper else None)
        return record, None
    if helper and helper[0] != record.get('helper'):
        if helper[1]:
            return record, None  # the helper is still working
        record['helper'] = helper[0]
        if version != record['version']:
            message = updated(record['version'], version)
            record['version'] = version
            return record, message
        return record, failed(version)
    if version != record['version']:  # the helper is already gone
        message = updated(record['version'], version)
        record['version'] = version
        return record, message
    return record, None
