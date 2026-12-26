"""The private settings folder of the installing user, `~/.config/melsankel` (U5).

`reset` deletes the whole folder. When the installation also had to create `~/.config` itself, that is noted in the
folder (a marker file), so `reset` removes `~/.config` too if nothing else lives there.
"""
from __future__ import annotations

import os
from pathlib import Path

MARKER = '.created-config-parent'


def make_folder(folder: Path, *, uid: int | None = None, gid: int | None = None) -> Path:
    """Create `folder` (mode 0700). If its parent `.config` is created on the way, note it in the folder."""
    folder = Path(folder)
    parent_was_missing = folder.name == 'melsankel' and folder.parent.name == '.config' and not folder.parent.exists()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if parent_was_missing:
        note_created_parent(folder, uid=uid, gid=gid)
    return folder


def note_created_parent(folder: Path, *, uid: int | None = None, gid: int | None = None) -> None:
    marker = Path(folder) / MARKER
    marker.write_text('')
    marker.chmod(0o600)
    if uid is not None and os.geteuid() == 0:
        os.chown(marker, uid, gid if gid is not None else -1)
