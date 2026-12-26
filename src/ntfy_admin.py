"""Users, access rules and the publisher token of the ntfy server (20.3, 31, N3).

Three users: the administrator (management by hand), `publisher` (may only write to the two topics; its
access token is what melSanKel uses to send) and `reader` (may only read; for phones). Nothing here prints
a password or a token. `ntfy_init` in cli/notify.py calls `provision` with a function that runs the `ntfy`
command inside the container.
"""
from __future__ import annotations

import re
from typing import Callable

TOPICS = ('lab-alerts', 'lab-info')
TOKEN = re.compile(r'tk_[A-Za-z0-9]+')
SECRET_WORDS = re.compile(r'(tk_[A-Za-z0-9]+|NTFY_PASSWORD=\S+)')


class NtfyError(RuntimeError):
    pass


def clean(text: str, limit: int = 300) -> str:
    """The tail of a command's output with tokens removed: safe to show."""
    return ' '.join(SECRET_WORDS.sub('***', text or '').split())[-limit:]


# `run(args, password=None) -> (returncode, output)` runs `ntfy ARGS` in the container;
# `password` is handed over as NTFY_PASSWORD (never as an argument).
Runner = Callable[..., tuple]


def _must(run: Runner, args: list[str], what: str, password: str | None = None, allow: str = '') -> str:
    code, output = run(args, password=password)
    if code and not (allow and allow in (output or '').lower()):
        raise NtfyError(f'ntfy: {what} failed ({clean(output) or "no output"}).')
    return output or ''


def users(env: dict) -> list[tuple[str, str, str]]:
    """(name, password, role) of the three users; refuses names that would collide."""
    found = [(env['NTFY_ADMIN_USER'], env['NTFY_ADMIN_PASSWORD'], 'admin'),
             (env['NTFY_PUBLISHER_USER'], env['NTFY_PUBLISHER_PASSWORD'], 'user'),
             (env['NTFY_READER_USER'], env['NTFY_READER_PASSWORD'], 'user')]
    if len({name for name, _, _ in found}) != 3:
        raise NtfyError('ntfy: the administrator, publisher and reader names must differ. '
                        'Use another system user name or reset the installation.')
    for name, password, _ in found:
        if not name or not password:
            raise NtfyError('ntfy: a user name or password is missing from ntfy/.env.')
    return found


def provision(run: Runner, env: dict) -> str:
    """Create the users and access rules (safe to repeat) and return the publisher token."""
    for name, password, role in users(env):
        _must(run, ['user', 'add', f'--role={role}', name], f'creating the user {name}', password, allow='already exists')
    publisher, reader = env['NTFY_PUBLISHER_USER'], env['NTFY_READER_USER']
    for topic in TOPICS:
        _must(run, ['access', publisher, topic, 'write-only'], f'allowing {publisher} to write to {topic}')
        _must(run, ['access', reader, topic, 'read-only'], f'allowing {reader} to read {topic}')
    token = env.get('NTFY_PUBLISHER_TOKEN', '')
    listing = _must(run, ['token', 'list', publisher], 'listing tokens')
    if token and token in listing:
        return token
    created = _must(run, ['token', 'add', '--label=melsankel', publisher], 'creating the publisher token')
    found = TOKEN.search(created)
    if not found:
        raise NtfyError('ntfy: the answer to "token add" did not contain a token.')
    return found.group(0)


def new_password_for_reader(run: Runner, env: dict, password: str) -> None:
    """Give the reader (phones) a new password (5.8). The old one stops working at once."""
    _must(run, ['user', 'change-pass', env['NTFY_READER_USER']], 'changing the reader password', password)


def add_token(run: Runner, env: dict) -> str:
    """A second publisher token next to the old one, so nothing sends with a token that is already gone."""
    created = _must(run, ['token', 'add', '--label=melsankel', env['NTFY_PUBLISHER_USER']], 'creating the publisher token')
    found = TOKEN.search(created)
    if not found:
        raise NtfyError('ntfy: the answer to "token add" did not contain a token.')
    return found.group(0)


def remove_other_tokens(run: Runner, env: dict, keep: str) -> int:
    """Every publisher token except `keep` is removed, after every sender has the new one. Safe to repeat."""
    publisher = env['NTFY_PUBLISHER_USER']
    listing = _must(run, ['token', 'list', publisher], 'listing tokens')
    removed = 0
    for token in sorted(set(TOKEN.findall(listing)) - {keep}):
        _must(run, ['token', 'remove', publisher, token], 'removing an old publisher token', allow='not found')
        removed += 1
    return removed


# --- a device of the person, such as a NAS or a script -------------------------------------------------------------------------
DEVICE_TOPIC = 'lab-info'
DEVICE = re.compile(r'[a-z0-9][a-z0-9_-]{0,31}')


def devices(run: Runner) -> list[str]:
    """The devices that `mlsk ntfy-device` added: users that may only write, and only to the topic for devices."""
    found: dict[str, list[str]] = {}
    name = ''
    for line in _must(run, ['user', 'list'], 'listing the users').splitlines():
        start = re.match(r'user (\S+) \(role: (\w+)', line)
        if start:
            name = start[1]
            found[name] = [] if start[2] == 'user' else ['']
        elif line.startswith('- ') and name:
            found[name].append(line[2:].strip())
    return sorted(name for name, access in found.items() if access == [f'write-only access to topic {DEVICE_TOPIC}'])


def add_device(run: Runner, name: str, password: str) -> str:
    """A user that may only write to one topic, and its token. `password` is never used again: the device signs in with the token."""
    _must(run, ['user', 'add', '--role=user', name], f'creating the user {name}', password)
    try:
        _must(run, ['access', name, DEVICE_TOPIC, 'write-only'], f'allowing {name} to write')
        found = TOKEN.search(_must(run, ['token', 'add', '--label=device', name], 'creating the token'))
        if not found:
            raise NtfyError('ntfy: the answer to "token add" did not contain a token.')
    except NtfyError:
        run(['user', 'remove', name])
        raise
    return found.group(0)


def remove_device(run: Runner, name: str) -> None:
    """Its token stops working at once."""
    _must(run, ['user', 'remove', name], f'removing {name}')


def browser_keys(run: Runner) -> dict[str, str]:
    """The pair of keys for notifications in the browser, made by ntfy itself. Empty when this ntfy cannot make one."""
    code, output = run(['webpush', 'keys'])
    found = dict(re.findall(r'web-push-(public|private)-key: ([A-Za-z0-9_-]{40,})', output or ''))
    return {f'NTFY_WEB_PUSH_{kind.upper()}_KEY': value for kind, value in found.items()} if code == 0 and len(found) == 2 else {}
