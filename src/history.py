"""Who changed what on this server and when, for good. Two histories: the people (`mlsk people history`) and everything else (`mlsk history`).

Each is a file with one JSON object in a line, so another program can show it too; the fields are in docs/history.md and the events in
history_events.py. Lines are only ever added. No password, key, token or email address is in it, and nothing of what is in the files of people.
A restore puts the older history back and joins it with what happened since (`join`).

`change_journal.py` is something else: what the installation changed in the system, for the removal."""
from __future__ import annotations

import datetime
import json
import os
import pwd
import re
import secrets
import sys
import time
from pathlib import Path

import acting
import file_owner
from history_events import CHANGES, EVENTS, PEOPLE
from terminal_format import format_time, status

VERSION = 1
FILES = {PEOPLE: '_lab/history-people.jsonl', CHANGES: '_lab/history-changes.jsonl'}
NAMES = tuple(Path(file).name for file in FILES.values())
ACTOR = 'MLSK_ACTOR'  # the Telegram bot sets it, also for the commands that it starts
SERVER = {'type': 'server', 'name': 'server'}


def actor() -> dict:
    """Who does it: the person who is signed in, also with sudo, or the server itself when a timer started it."""
    if os.environ.get(ACTOR):
        return {'type': 'program', 'name': os.environ[ACTOR]}
    name = os.environ.get(acting.PERSON) or (os.environ.get('SUDO_USER') if os.geteuid() == 0 else '')
    if name and name != 'root':
        return {'type': 'person', 'name': name}
    if os.geteuid() == 0 and not (os.environ.get('SSH_CONNECTION') or sys.stdin and sys.stdin.isatty()):
        return dict(SERVER)
    try:
        return {'type': 'person', 'name': pwd.getpwuid(os.geteuid()).pw_name}
    except KeyError:
        return {'type': 'person', 'name': str(os.geteuid())}


def _clean(value):
    """A name is one line of text, also when somebody wrote something else in it."""
    if isinstance(value, str):
        return ' '.join(re.sub(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]', ' ', value).split())
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items()}
    return [_clean(item) for item in value] if isinstance(value, (list, tuple)) else value


def entry(event, *, name='', id='', by=None, ok=True, **data) -> dict:
    kind, name, data = EVENTS[event], _clean(name), _clean(data)
    fields = {'name': name, **data}
    return {'version': VERSION, 'id': secrets.token_hex(8), 'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'event': event, 'actor': by or actor(),
            'subject': {'type': kind.subject, 'id': id, 'name': name}, 'data': data, 'result': 'done' if ok else 'failed',
            'text': kind.text(fields) if callable(kind.text) else kind.text.format(**fields)}


def _write(path, lines, flags) -> None:
    new = not path.exists()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | flags, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        if new:
            file_owner.as_folder(path, path)
        stream.write(''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in lines))
        stream.flush()
        os.fsync(stream.fileno())


def add(event, *, root=None, **values) -> None:
    """One more line. It never stops the change that it tells about; what could not be written is said.

    The changes begin with the end of the installation: everything before belongs to that one line."""
    if root is None:
        import cli.base as base
        root = base.ROOT
    path = Path(root) / FILES[EVENTS[event].journal]
    if EVENTS[event].journal == CHANGES and not event.startswith('server.') and not path.exists():
        return
    try:
        _write(path, [entry(event, **values)], os.O_APPEND)
    except OSError as error:
        status('', f'This change is not in the history, it could not be written: {error.strerror}', 'warning', file=sys.stderr)


def installed(root, version) -> None:
    """The first line. The end of the installation can be shown more than once."""
    if not (Path(root) / FILES[CHANGES]).exists():
        add('server.installed', root=root, to=version)


def _moment(stamp) -> dict:
    """The time of a backup, `20261227T020000Z`: as a person reads it, and for a program."""
    moment = datetime.datetime.strptime(stamp, '%Y%m%dT%H%M%SZ').replace(tzinfo=datetime.timezone.utc)
    return {'backup': format_time(moment), 'backup_time': moment.strftime('%Y-%m-%dT%H:%M:%SZ')}


def restored(root, stamp, service='', name='') -> None:
    """A restore of everything, or of one service."""
    import history_versions
    add('service.restored' if service else 'server.restored', root=root, id=service, name=name, **_moment(stamp))
    history_versions.look_quietly(root, tell=False, only=service or None)  # older versions are back, and that is no update


def _lines(path) -> list[dict]:
    """A line that was cut by a power failure is left out, the others count."""
    found = []
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except FileNotFoundError:
        return []
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and {'id', 'time', 'actor', 'subject', 'text'} <= item.keys():
            found.append(item)
    return found


def load(root, journal) -> list[dict]:
    """From the oldest to the newest."""
    return sorted(_lines(Path(root) / FILES[journal]), key=lambda item: item['time'])


def join(before, restored) -> None:
    """`before`: the history until the restore, `restored`: the one from the backup. Both stay, each line once."""
    known, target = _lines(restored), Path(restored)
    seen = {item['id'] for item in known}
    more = [item for item in _lines(before) if item['id'] not in seen]
    if more:
        temporary = target.with_name('.' + target.name + '.tmp')
        temporary.unlink(missing_ok=True)
        _write(temporary, sorted([*known, *more], key=lambda item: item['time']), os.O_EXCL)
        os.replace(temporary, target)


def of_person(entries, name, listed=()) -> list[dict]:
    """The lines about one person, also those with an earlier name. `listed`: the people of now, who are found by the address too."""
    wanted = name.casefold()
    ids = {item['subject']['id'] for item in entries if item['subject']['type'] == 'person' and item['subject']['name'].casefold() == wanted}
    ids |= {person['id'] for person in listed if wanted in (person['name'].casefold(), person['email'].casefold())}
    return [item for item in entries if item['subject']['id'] in ids - {''}]
