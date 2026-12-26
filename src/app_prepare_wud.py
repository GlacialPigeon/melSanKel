"""Materialize a validated WUD layer in an unpublished Compose project.

This is a building block for a later App Manager integration. It does not
change installed projects, the registry, deployment state, Docker or WUD.
The caller is responsible for creating and owning the isolated project folder.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from app_deploy import check_staged
from app_generate_wud import OVERRIDE_FILENAME
from app_manifest import ManifestError, WUD_REASON
from compose_files import SOURCE_OVERRIDES

INPUT_FILES = ("manifest.json", "compose.yaml", *SOURCE_OVERRIDES, ".env")


def _fingerprint(folder: Path) -> dict[str, str]:
    """Capture source bytes and file membership without following symlinks."""
    snapshot = {}
    for name in INPUT_FILES:
        path = folder / name
        if path.is_symlink():
            raise ManifestError("staged manifest and Compose must not be symlinks")
        if not path.exists():
            if name in ("manifest.json", "compose.yaml"):
                raise ManifestError("staging files are incomplete or unsafe")
            continue
        if not path.is_file():
            raise ManifestError("staging files are incomplete or unsafe")
        snapshot[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def prepare_wud_layer(folder: Path, *, docker="docker", check=check_staged,
                      project_dir=None) -> Path:
    """Write the already-validated WUD layer, only into an unpublished folder.

    Uses the existing WUD generator and Docker Compose preview. Creating the
    file is exclusive and atomic: an existing file is never overwritten.
    No deploy or transaction rollback is performed by this helper.
    """
    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir():
        raise ManifestError("staged application directory is missing or unsafe")
    target = folder / OVERRIDE_FILENAME
    if target.exists() or target.is_symlink():
        raise ManifestError(WUD_REASON)
    before = _fingerprint(folder)
    extra = {} if project_dir is None else {"project_dir": project_dir}
    result = check(folder, docker=docker, verify_wud=True, _capture_wud=True, **extra)
    if result.get("ready") is not True:
        raise ManifestError(result.get("reason") or
                            WUD_REASON)
    rendered = result.get("_managed_wud_yaml")
    if not isinstance(rendered, str) or not rendered:
        raise ManifestError(WUD_REASON)
    if _fingerprint(folder) != before or target.exists() or target.is_symlink():
        raise ManifestError("staging content changed during preflight")

    # No-replace link publication avoids exposing a partially written layer.
    descriptor, temporary = tempfile.mkstemp(prefix=".mlsk-wud-", dir=folder)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = -1
            stream.write(rendered.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        if _fingerprint(folder) != before:
            raise ManifestError("staging content changed during preflight")
        if target.exists() or target.is_symlink():
            raise ManifestError(WUD_REASON)
        # Atomic, fails if target was created concurrently, including symlinks.
        os.link(temporary, target, follow_symlinks=False)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        os.unlink(temporary)
    return target
