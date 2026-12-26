"""Whether a person wants a user application to be running.

`mlsk start` records it and `mlsk stop` clears it, so `mlsk watch` reports an
application that is down only when it should be up. Applications without a web
address have no Uptime Kuma monitor to carry this, so the record is its own file.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from app_registry import give_to_owner

FILE = "app-intent.json"


def _path(root: Path) -> Path:
    return Path(root) / "_lab" / FILE


def _read(root: Path, *, strict: bool = False) -> dict:
    """The recorded applications. `strict` (before a write): a file that exists but cannot be read is an error, because
    writing it again would forget every other application."""
    path = _path(root)
    try:
        if path.is_symlink():
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    except OSError:
        if strict:
            raise
        return {}
    return {slug: True for slug, wanted in value.items() if wanted is True} if isinstance(value, dict) else {}


def wanted(root: Path, slug: str) -> bool:
    return _read(root).get(slug, False)


def set_running(root: Path, slug: str, running: bool) -> None:
    values = _read(root, strict=True)
    if running:
        values[slug] = True
    else:
        values.pop(slug, None)
    path = _path(root)
    if path.is_symlink():
        raise OSError("app-intent.json must not be a symbolic link")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".intent-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        give_to_owner(descriptor, path)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(values, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
