"""Side-effect-free AutoKuma static-monitor preflight for saved applications.

Uses the existing melSanKel AutoKuma file-based configuration convention.
Checks only local files and potential static-monitor collisions. No Kuma API,
Docker commands, file writes or monitor activation take place.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from app_manifest import registry_entry, validate_manifest

MAX_ENV_BYTES = 256 * 1024
MAX_MONITOR_BYTES = 256 * 1024
MAX_MONITOR_FILES = 1024
REQUIRED_SETTINGS = {
    "AUTOKUMA__STATIC_MONITORS": "/monitors",
    "AUTOKUMA__FILES__ENABLED": "true",
    "AUTOKUMA__DOCKER__ENABLED": "false",
    "AUTOKUMA__ON_DELETE": "keep",
}


def _read_regular_file(path: Path, limit: int) -> bytes:
    """Open without following symlinks, and reject non-files and oversized data."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("not a bounded regular file")
        content = bytearray()
        while len(content) <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - len(content)))
            if not chunk:
                break
            content.extend(chunk)
        if len(content) > limit:
            raise ValueError("file exceeds size limit")
        return bytes(content)
    finally:
        os.close(fd)


def _static_config_ready(content: bytes) -> bool:
    """Parse only AutoKuma's required static settings; never return credentials."""
    seen = {}
    for line in content.decode("utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        key = key.strip()
        if key not in REQUIRED_SETTINGS:
            continue
        if key in seen:
            return False
        raw = raw.strip()
        if raw.startswith('"') and raw.endswith('"'):
            value = json.loads(raw).replace("$$", "$")
        elif raw.startswith("'") and raw.endswith("'"):
            value = raw[1:-1]
        else:
            value = raw
        seen[key] = value
    return seen == REQUIRED_SETTINGS


def autokuma_draft_ready(manifest: dict, domain: str, stacks: Path) -> bool:
    """Verify an unoccupied static HTTP monitor slot with AutoKuma configured.

    This does not prove Kuma credentials work, monitor creation can succeed,
    any Uptime Kuma monitor is unique, or rollback is possible. Those must
    be verified separately before enabling application deployment.
    """
    try:
        normalized = validate_manifest(manifest)
        if not normalized["integrations"]["kuma"] or not normalized["web"]["enabled"]:
            # Headless container monitor support is not verified.
            return False
        entry = registry_entry(normalized, domain)
        name, url, slug = entry["name"], entry["url"], entry["slug"]
        if not all(isinstance(item, str) and item for item in (name, url, slug)):
            return False

        root = Path(stacks)
        auto = root / "autokuma"
        monitors = auto / "monitors"
        if any(path.is_symlink() or not path.is_dir()
               for path in (root, auto, monitors)):
            return False
        if not _static_config_ready(_read_regular_file(auto / ".env", MAX_ENV_BYTES)):
            return False

        candidate_path = monitors / (slug + ".json")
        if candidate_path.exists() or candidate_path.is_symlink():
            return False

        candidates = list(monitors.iterdir())
        if len(candidates) > MAX_MONITOR_FILES:
            return False
        for path in candidates:
            if path.is_symlink():
                return False
            if path.suffix.lower() != ".json":
                continue
            if not path.is_file():
                return False
            document = json.loads(_read_regular_file(path, MAX_MONITOR_BYTES))
            if not isinstance(document, dict):
                return False
            kind = document.get("type")
            if not isinstance(kind, str) or not kind:
                return False
            if kind == "tag":
                continue
            current_name = document.get("name")
            if not isinstance(current_name, str) or not current_name.strip():
                return False
            if current_name.casefold() == name.casefold():
                return False
            current_url = document.get("url")
            if current_url is not None:
                if not isinstance(current_url, str):
                    return False
                if current_url.rstrip("/") == url.rstrip("/"):
                    return False
        return True
    except Exception:
        # Never expose credentials or contents of existing monitor files.
        return False
