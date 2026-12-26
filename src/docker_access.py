"""Whether this session may use Docker.

The installation and a restore add the user to the group `docker`. A session reads its groups at the sign-in, so the one that
was open meanwhile has no access until the next sign-in. Docker works then, only not from here: asked in such a session, every
service looked broken (found on the Raspberry Pi).
"""
from __future__ import annotations

import grp
import os
import pwd

SOCKET = '/var/run/docker.sock'
TEXT = 'This SSH session has no access to Docker yet. Connect again:'


def session_is_older() -> bool:
    """The user is in the group, this session is not."""
    if os.geteuid() == 0 or os.access(SOCKET, os.W_OK):
        return False
    try:
        group = grp.getgrnam('docker')
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return False
    return user in group.gr_mem and group.gr_gid not in (*os.getgroups(), os.getegid())


def reconnect(user: str, address: str) -> list[str]:
    return ['exit', f'ssh {user}@{address}']
