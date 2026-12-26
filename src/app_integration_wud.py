"""Read-only WUD preflight for a saved App Manager Compose project.

Checks existing global WUD settings, selected live trigger identifiers and
whether every image-based service can receive the existing opt-in labels.
Never changes the source Compose, writes an override, runs an update or
changes WUD. Passing is not proof that a future container is monitored.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Callable

import yaml

import channels
import wud_api
from app_manifest import validate_manifest
from setup_config import load as load_setup

MAX_ENV_BYTES = 256 * 1024
MAX_COMPOSE_BYTES = 2 * 1024 * 1024
MAX_SERVICES = 256
REQUIRED = {
    "WUD_WATCHER_LOCAL_WATCHBYDEFAULT": "false",
    "WUD_WATCHER_LOCAL_WATCHALL": "true",
    "WUD_WATCHER_LOCAL_WATCHEVENTS": "true",
    "WUD_TRIGGER_DOCKERCOMPOSE_MEL_AUTO": "false",
    "WUD_TRIGGER_DOCKERCOMPOSE_MEL_ROLLBACK": "true",
    "WUD_TRIGGER_DOCKERCOMPOSE_MEL_STRICT_DIGEST": "true",
}
CREDENTIALS = ("WUD_AUTH_ADMIN_USER", "WUD_AUTH_ADMIN_PASSWORD")


def _read(path: Path, limit: int, *, secret: bool = False) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_size > limit or
                secret and (info.st_mode & 0o077)):
            raise ValueError("unsupported WUD file")
        result = bytearray()
        while len(result) <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - len(result)))
            if not chunk:
                break
            result.extend(chunk)
        if len(result) > limit:
            raise ValueError("oversized WUD file")
        return bytes(result)
    finally:
        os.close(fd)


def _env_ready(data: bytes) -> bool:
    required = set(REQUIRED) | set(CREDENTIALS)
    found = {}
    for line in data.decode("utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "=" not in line:
            return False
        key, raw = line.split("=", 1)
        key = key.strip()
        if key not in required:
            continue
        if key in found:
            return False
        raw = raw.strip()
        if raw.startswith('"') or raw.endswith('"'):
            if not (raw.startswith('"') and raw.endswith('"')):
                return False
            value = json.loads(raw)
        elif raw.startswith("'") or raw.endswith("'"):
            if not (raw.startswith("'") and raw.endswith("'")):
                return False
            value = raw[1:-1]
        else:
            value = raw
        if not isinstance(value, str) or len(value) > 1024:
            return False
        found[key] = value
    return (all(found.get(key) == value for key, value in REQUIRED.items())
            and all(isinstance(found.get(key), str) and found[key].strip()
                    for key in CREDENTIALS))


def _labels(service: dict) -> dict | None:
    raw = service.get("labels", {})
    if isinstance(raw, dict):
        if not all(isinstance(key, str) and
                   isinstance(value, (str, bool, int, float))
                   for key, value in raw.items()):
            return None
        return raw
    if isinstance(raw, list):
        result = {}
        for item in raw:
            if not isinstance(item, str) or "=" not in item:
                return None
            key, value = item.split("=", 1)
            if not key or key in result:
                return None
            result[key] = value
        return result
    return None


def _compose_label_ready(data: bytes) -> bool:
    document = yaml.safe_load(data.decode("utf-8"))
    if not isinstance(document, dict) or document.get("include"):
        return False
    services = document.get("services")
    if (not isinstance(services, dict) or
            not 1 <= len(services) <= MAX_SERVICES):
        return False
    for service in services.values():
        if not isinstance(service, dict):
            return False
        image = service.get("image")
        # Build-only and interpolated references are not proven watchable
        # until the image value is resolved and verified separately.
        if (not isinstance(image, str) or not image.strip() or
                "$" + "{" in image or "$$" in image):
            return False
        labels = _labels(service)
        if labels is None:
            return False
        for key in ("wud.watch", "wud.watch.digest"):
            if key not in labels:
                continue  # A later transaction may supply its own override.
            if labels[key] is not True and str(labels[key]).lower() != "true":
                return False
    return True


def wud_draft_ready(
    manifest: dict,
    stacks: Path,
    staged_compose: Path,
    *,
    config: dict | None = None,
    trigger_reader: Callable[[Path], object] | None = None,
) -> bool:
    """Check WUD monitoring feasibility without creating or editing resources.

    Does not prove that labels are already installed, future WUD discovery
    will succeed, or that a Docker update and its rollback can be executed.
    """
    try:
        normalized = validate_manifest(manifest)
        if normalized["integrations"]["wud"] is not True:
            return False
        root = Path(stacks)
        saved = config if config is not None else load_setup()
        if not isinstance(saved, dict):
            return False
        paths, settings = saved.get("paths"), saved.get("notifications")
        if not isinstance(paths, dict) or not isinstance(settings, dict):
            return False
        channel = settings.get("channel")
        if not channels.known(channel):
            return False
        if (not isinstance(paths.get("stacks_dir"), str) or
                Path(paths["stacks_dir"]) != root or not root.is_absolute() or
                root.is_symlink() or not root.is_dir()):
            return False
        wud = root / "wud"
        if wud.is_symlink() or not wud.is_dir():
            return False
        if not _env_ready(_read(wud / ".env", MAX_ENV_BYTES, secret=True)):
            return False
        source = Path(staged_compose)
        if (source.is_symlink() or source.parent.is_symlink() or
                not source.parent.is_dir() or source.name != "compose.yaml"):
            return False
        if not _compose_label_ready(_read(source, MAX_COMPOSE_BYTES)):
            return False
        reader = trigger_reader if trigger_reader is not None else wud_api.state
        active = reader(root)
        if (not isinstance(active, (list, tuple)) or
                any(not isinstance(name, str) for name in active)):
            return False
        expected = set(wud_api.expected_triggers(channel))
        return expected <= {name.lower() for name in active}
    except Exception:
        # Never reveal WUD credentials or overwrite user Compose content.
        return False
