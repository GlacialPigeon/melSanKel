"""A sign-in to Vaultwarden that is used later: first the person signs in, then the passwords change, then they are saved (130).

The CLI of Vaultwarden keeps its data in the home folder of the account of the installation and refuses root, so both parts run as that
account (`mlsk internal vault-open` and `vault-save`). Between them the session is only in the memory of this command."""
from __future__ import annotations

import os
import signal
import subprocess
import sys

import catalogue
from terminal_format import same_screen

PROGRAM = '/usr/local/bin/mlsk'


def _as_person() -> dict:
    """Without sudo: that would put a terminal of its own between the person and the questions."""
    if os.geteuid():
        return {}
    import pwd
    account = pwd.getpwuid(catalogue.USER_UID)
    return {'user': account.pw_uid, 'group': account.pw_gid, 'extra_groups': os.getgrouplist(account.pw_name, account.pw_gid),
            'env': {**os.environ, 'HOME': account.pw_dir, 'USER': account.pw_name, 'LOGNAME': account.pw_name}}


def _run(command, *, pass_fds=(), env=None) -> int:
    """Ctrl+C reaches the other program too. That one ends, and this one goes on with what it says."""
    options = _as_person()
    sys.stdout.flush()
    with same_screen(options.get('user')) as screen:
        options['env'] = {**(options.get('env') or os.environ), **screen, **(env or {})}
        before = signal.signal(signal.SIGINT, lambda *_: None)  # not SIG_IGN: the other program would inherit that
        try:
            return subprocess.run(command, pass_fds=pass_fds, **options).returncode
        finally:
            signal.signal(signal.SIGINT, before)


def sign_in(one: bool) -> str:
    """The session, or '' when the person stopped or nobody can type. `one`: a single password."""
    if not sys.stdin.isatty():
        return ''
    reading, writing = os.pipe()
    try:
        code = _run([PROGRAM, 'internal', 'vault-open', str(writing), 'one' if one else 'more'], pass_fds=(writing,))
    finally:
        os.close(writing)
        with os.fdopen(reading) as answer:
            session = answer.read().strip()
    return session if code == 0 else ''


def save(session: str) -> bool:
    return bool(session) and _run([PROGRAM, 'internal', 'vault-save'], env={'BW_SESSION': session}) == 0
