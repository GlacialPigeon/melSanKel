"""Sequential filesystem-only preparation for saved applications.

No Docker resources, certificates, DNS records or proxy hosts are changed.
Every application uses its own journal and rollback. The complete batch
must pass Compose preflight before preparing any project. The caller owns
the global melSanKel operation lock throughout preflight and execution.
"""
from __future__ import annotations

from pathlib import Path
import hashlib

from app_batch import check_batch
from app_deploy import check_staged
from app_install import prepare_registered, staged_files
from app_manifest import ManifestError
from app_registry import read_user_apps
from app_transaction import read as read_transaction


def _stage_fingerprint(folder: Path) -> dict:
    """Content fingerprint for the entire staged input of one app."""
    folder = Path(folder)
    if folder.is_symlink() or not folder.is_dir():
        raise ManifestError("unsafe staged application directory")
    names = staged_files(folder)
    fingerprint = {}
    for name in names:
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ManifestError("unsafe or missing staged file: " + name)
        fingerprint[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return fingerprint


def prepare_batch(stacks: Path, stages: list[Path], *,
                  check=check_staged, prepare=prepare_registered) -> dict:
    """Prepare apps in selection order; never undo a completed earlier app.

    A failure stops the batch. Only the failing app's own preparation function
    is permitted to roll back its changes. If its rollback cannot be confirmed,
    this report says so explicitly, and does not attempt further recovery.
    """
    stacks = Path(stacks)
    stages = [Path(path) for path in stages]
    snapshots = [_stage_fingerprint(stage) for stage in stages]
    report = check_batch(stacks, stages, check=check)
    if snapshots != [_stage_fingerprint(stage) for stage in stages]:
        raise ManifestError("staged files changed during the group-wide preflight")
    if not report["ready"]:
        return {"status": "blocked", "prepared": [], "failed": None,
                "remaining": report["order"], "preflight": report}
    names = report["order"]
    completed = []
    for index, (slug, stage) in enumerate(zip(names, stages)):
        try:
            if _stage_fingerprint(stage) != snapshots[index]:
                raise ManifestError("staged app changed after the group-wide preflight")
            # Revalidate state immediately before committing each app.
            record = next((item for item in read_user_apps(stacks)
                           if item["entry"]["slug"] == slug), None)
            if record is None or record["entry"].get("deployment", "saved") != "saved":
                raise ManifestError("application is no longer a saved draft")
            result = prepare(stage, stacks, check=check)
            current = next((item for item in read_user_apps(stacks)
                            if item["entry"]["slug"] == slug), None)
            journal = read_transaction(stacks, slug)
            if (not isinstance(result, dict) or result.get("state") != "prepared" or
                    current is None or current["entry"]["deployment"] != "prepared" or
                    not journal or journal["status"] != "completed"):
                raise ManifestError("prepared state could not be verified")
        except Exception as error:
            try:
                journal = read_transaction(stacks, slug)
            except (OSError, ValueError):
                journal = None
            return {"status": "stopped", "prepared": completed,
                    "failed": slug, "remaining": names[index + 1:],
                    "error": type(error).__name__,
                    "transaction": journal["status"] if journal else "not-found",
                    "rollback": ("verified" if journal and
                                 journal["status"] == "rolled-back" else "not-confirmed")}
        completed.append(slug)
    return {"status": "completed", "prepared": completed,
            "failed": None, "remaining": []}
