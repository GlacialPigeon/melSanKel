"""Who types the command, and for which account it runs.

The settings and files of melSanKel belong to the account of the installation. Another administrator of the server (`mlsk ssh`) has
an account of his own, so his command goes on as that account, and the history still gets his name."""
from __future__ import annotations

import os
import pwd
import re
import sys
from pathlib import Path

PERSON = 'MLSK_PERSON'  # who it is, when the command runs for the account of the installation
AS_ROOT = ('ssh',)      # changes the system itself, so sudo comes first
HELP = ('help', '-h', '--help')


def person() -> str:
    """The account that the person signed in with; empty for root and for a timer."""
    name = os.environ.get(PERSON) or os.environ.get('SUDO_USER') or ''
    if not name:
        try:
            name = pwd.getpwuid(os.getuid()).pw_name
        except KeyError:
            return ''
    return name if name != 'root' and re.fullmatch(r'[a-z_][a-z0-9_.-]*', name) else ''


def command(program: Path, arguments: list, *, uid=None) -> list | None:
    """The command that has to run in the place of this one, or None when it can go on. `program`: labctl.py in the folder of the services.

    With sudo only the environment changes: the settings are found by the account of the installation."""
    uid = os.geteuid() if uid is None else uid
    try:
        owner = pwd.getpwuid(program.parent.stat().st_uid)
    except (KeyError, OSError):
        return None
    if owner.pw_uid == 0 or not arguments or arguments[0] in HELP or arguments[1:2] and arguments[1] in HELP or arguments[:2] == ['internal', 'complete']:
        return None
    if uid == 0:
        if os.environ.get('SUDO_USER') and person() not in ('', owner.pw_name):
            os.environ[PERSON] = person()
            os.environ.update(SUDO_USER=owner.pw_name, SUDO_UID=str(owner.pw_uid), SUDO_GID=str(owner.pw_gid))
        return None
    if uid == owner.pw_uid:
        return None
    if arguments[0] in AS_ROOT:
        return ['sudo', '--', sys.executable, str(program), *arguments]
    peer = os.environ.get('SSH_CONNECTION', '')
    return ['sudo', '-H', '-u', owner.pw_name, '--', 'env', f'{PERSON}={person()}', *([f'MLSK_SSH_PEER={peer}'] if peer else []), sys.executable, str(program), *arguments]


def as_root(arguments: list) -> None:
    """Called when the command can be read, so a wrong one is said before sudo asks for a password."""
    if arguments[0] in AS_ROOT and os.geteuid() != 0:
        sys.stdout.flush()
        os.execvp('sudo', ['sudo', '--', sys.executable, str(Path(sys.argv[0]).resolve()), *arguments])


def go_on(program: Path, arguments: list) -> None:
    """Called before anything reads the settings. Does not return when another account takes over."""
    other = command(program, arguments)
    if other:
        sys.stdout.flush()
        os.execvp(other[0], other)
