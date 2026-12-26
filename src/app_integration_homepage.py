"""Read-only Homepage readiness check for one saved App Manager web app.

Uses the same parsing and insertion checks as homepage_sync without calling
its writing sync() function. No files are created or modified and no live
Homepage HTTP request is made. A passing result is not deployment approval.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import yaml

import homepage_sync
from app_manifest import registry_entry, validate_manifest

MAX_SERVICES_BYTES = 2 * 1024 * 1024
MAX_STATE_BYTES = 1024 * 1024


def _read_optional(path: Path, limit: int) -> bytes | None:
    """Read a regular file without following a symlink or blocking on a FIFO."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("unsupported Homepage file")
        content = bytearray()
        while len(content) <= limit:
            part = os.read(fd, min(65536, limit + 1 - len(content)))
            if not part:
                break
            content.extend(part)
        if len(content) > limit:
            raise ValueError("Homepage file is too large")
        return bytes(content)
    finally:
        os.close(fd)


def homepage_draft_ready(manifest: dict, domain: str, stacks: Path) -> bool:
    """Check whether the current Homepage format permits a new managed link.

    The result is only a filesystem and name-collision preflight. It does not
    prove Homepage is running, the user has access, the proxy works, the
    generated entry can be committed, or its rollback is possible.
    """
    try:
        normalized = validate_manifest(manifest)
        if not normalized["web"]["enabled"] or not normalized["integrations"]["homepage"]:
            return False
        entry = registry_entry(normalized, domain)
        root = Path(stacks)
        homepage = root / "homepage"
        config = homepage / "config"
        if any(not folder.is_dir() or folder.is_symlink()
               for folder in (root, homepage, config)):
            return False

        data = _read_optional(config / "services.yaml", MAX_SERVICES_BYTES)
        state_data = _read_optional(config / homepage_sync.STATE_NAME, MAX_STATE_BYTES)
        text = data.decode("utf-8") if data is not None else ""
        document = yaml.safe_load(text) if text.strip() else []
        document = document or []
        homepage_sync._check_shape(document)
        existing_names = homepage_sync._names(document)
        if len(existing_names) != len(set(existing_names)):
            return False

        state = (json.loads(state_data.decode("utf-8")) if state_data is not None
                 else {"version": 1, "entries": {}})
        if (not isinstance(state, dict) or state.get("version") != 1 or
                not isinstance(state.get("entries"), dict)):
            return False
        managed = state["entries"]
        if any(not isinstance(slug, str) or not isinstance(record, dict)
               for slug, record in managed.items()):
            return False
        name = entry["name"]
        if (entry["slug"] in managed or name in existing_names or
                any(record.get("name") == name for record in managed.values())):
            return False

        planned = homepage_sync.wanted([{
            "slug": entry["slug"],
            "name": name,
            "group": entry["group"],
            "icon": entry["icon"],
            "description": entry["description"],
            "url": entry["url"],
            "always": False,
            "deployment": "deployed",
            "integrations": {"homepage": True},
        }])
        if len(planned) != 1 or planned[0]["slug"] != entry["slug"]:
            return False

        candidate = homepage_sync._insert(text, planned)
        actual = yaml.safe_load(candidate)
        expected = homepage_sync._expected(document, planned)
        return homepage_sync._normalize(actual) == homepage_sync._normalize(expected)
    except Exception:
        # Fail closed without exposing Homepage contents or file paths.
        return False
