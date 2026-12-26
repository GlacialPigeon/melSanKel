"""Files of the user that a command with sudo writes again."""
from __future__ import annotations

import os


def as_folder(temporary, path) -> None:
    """The new file belongs to the owner of its folder, before it replaces the old one.

    A file of root would stop every command without sudo that needs it: `mlsk list` showed ERROR for What's Up Docker after
    `sudo mlsk ntfy-rotate`, and the history of the messages started again. As a normal user nothing changes.
    """
    if os.geteuid() == 0:
        owner = path.parent.stat()
        os.chown(temporary, owner.st_uid, owner.st_gid)
