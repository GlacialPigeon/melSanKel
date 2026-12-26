"""Durable journal for user application deployment operations.

The journal records intent and completed steps, never credentials or Compose
payloads. It does not itself start, stop, or delete Docker resources.
"""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from pathlib import Path

from app_manifest import ManifestError, SLUG_RE

STEPS = ("project", "docker", "dns", "npm", "certificate", "homepage", "kuma")
STATES = ("pending", "running", "done", "failed", "skipped")
# What an operation created, recorded before it acts so that an interrupted
# operation can be undone: only these resources are ever removed by recovery.
CREATED_KEYS = ("registry", "monitor", "homepage", "npm", "started")


def journal_path(root: Path, slug: str) -> Path:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ManifestError("invalid app identifier")
    return Path(root) / "_lab" / "app-transactions" / (slug + ".json")


def _write(path: Path, value: dict) -> None:
    if path.is_symlink():
        raise ManifestError("transaction journal must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise ManifestError("transaction directory must not be a symlink")
    fd, temporary = tempfile.mkstemp(prefix=".transaction-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _validate(value: object, slug: str) -> dict:
    base = {"version", "slug", "status", "steps"}
    if not isinstance(value, dict) or set(value) - {"created"} != base:
        raise ManifestError("malformed transaction journal")
    created = value.get("created", {})
    if (not isinstance(created, dict) or set(created) - set(CREATED_KEYS) or
            any(not isinstance(item, (bool, str)) for item in created.values())):
        raise ManifestError("malformed transaction journal")
    if value["version"] != 1 or value["slug"] != slug:
        raise ManifestError("transaction identity mismatch")
    if value["status"] not in ("open", "completed", "needs-recovery", "rolled-back"):
        raise ManifestError("unknown transaction status")
    steps = value["steps"]
    if not isinstance(steps, dict) or set(steps) != set(STEPS):
        raise ManifestError("invalid transaction steps")
    if any(step not in STATES for step in steps.values()):
        raise ManifestError("invalid step state")
    return value


def read(root: Path, slug: str) -> dict | None:
    path = journal_path(root, slug)
    if path.is_symlink():
        raise ManifestError("transaction journal must not be a symlink")
    if not path.exists():
        return None
    return _validate(json.loads(path.read_text(encoding="utf-8")), slug)


def begin(root: Path, slug: str) -> dict:
    """Start exactly one operation. Never overwrite an existing journal."""
    path = journal_path(root, slug)
    if path.is_symlink():
        raise ManifestError("transaction journal must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise ManifestError("transaction directory must not be a symlink")
    value = {"version": 1, "slug": slug, "status": "open",
             "steps": {step: "pending" for step in STEPS}}
    previous = read(root, slug)
    if previous is not None and previous["status"] in ("completed", "rolled-back"):
        # Keep the last closed journal available for audit, without making it
        # appear to be an unfinished transaction. Rename within the same dir.
        archive = path.with_name(path.stem + ".previous-" + uuid.uuid4().hex + ".json")
        os.replace(path, archive)
    # O_EXCL prevents accidentally losing an unfinished transaction.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return value


def mark(root: Path, slug: str, step: str, state: str) -> dict:
    if step not in STEPS or state not in STATES:
        raise ManifestError("invalid transaction step or state")
    value = read(root, slug)
    if value is None or value["status"] != "open":
        raise ManifestError("no open transaction")
    old = value["steps"][step]
    allowed = {"pending": {"running", "skipped"}, "running": {"done", "failed"},
               "failed": {"running"}, "done": set()}
    if state not in allowed[old]:
        raise ManifestError("invalid transaction transition")
    value["steps"][step] = state
    _write(journal_path(root, slug), value)
    return value


def record(root: Path, slug: str, key: str, value: bool | str = True) -> dict:
    """Remember that this operation is about to create one resource."""
    if key not in CREATED_KEYS or not isinstance(value, (bool, str)):
        raise ManifestError("invalid transaction record")
    current = read(root, slug)
    if current is None or current["status"] not in ("open", "needs-recovery"):
        raise ManifestError("no open transaction")
    current.setdefault("created", {})[key] = value
    _write(journal_path(root, slug), current)
    return current


def finish(root: Path, slug: str) -> dict:
    value = read(root, slug)
    if value is None or value["status"] != "open":
        raise ManifestError("no open transaction")
    if any(state in ("running", "failed") for state in value["steps"].values()):
        raise ManifestError("cannot complete unfinished or failed steps")
    if value["steps"]["project"] != "done":
        raise ManifestError("project must finish before transaction completion")
    if any(state not in ("done", "skipped") for state in value["steps"].values()):
        raise ManifestError("every deployment step must finish or be explicitly skipped")
    value["status"] = "completed"
    _write(journal_path(root, slug), value)
    return value


def require_recovery(root: Path, slug: str) -> dict:
    """Mark an interrupted transaction for explicit operator recovery.

    It never reverses an operation automatically: 'running' means the external
    operation might already have taken effect and must be inspected first.
    """
    value = read(root, slug)
    if value is None or value["status"] != "open":
        raise ManifestError("no open transaction awaiting recovery")
    value["status"] = "needs-recovery"
    _write(journal_path(root, slug), value)
    return value


def incomplete(root: Path, slug: str) -> bool:
    record = read(root, slug)
    return bool(record and record["status"] not in ("completed", "rolled-back"))


def mark_rolled_back(root: Path, slug: str) -> dict:
    """Close a failed operation only after its filesystem rollback is verified."""
    value = read(root, slug)
    if value is None or value["status"] not in ("open", "needs-recovery"):
        raise ManifestError("no open transaction to roll back")
    value["status"] = "rolled-back"
    _write(journal_path(root, slug), value)
    return value
