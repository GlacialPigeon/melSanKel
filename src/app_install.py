"""Install an isolated, already staged Compose project without starting Docker.

This is the filesystem phase only. Registration, NPM, DNS and monitoring are
deferred until the Compose lifecycle and recovery transaction are implemented.
No existing application directory is overwritten.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

from app_deploy import check_staged, explain
from app_generate_wud import OVERRIDE_FILENAME
from app_prepare_wud import prepare_wud_layer
from app_manifest import ManifestError, WUD_REASON
from compose_files import SOURCE_OVERRIDES

from app_tree import STAGE_FILES, extra_files  # noqa: E402


def staged_files(folder: Path) -> tuple[str, ...]:
    """Return the exact staged input, including existing user override layers and the person's own files."""
    folder = Path(folder)
    optional = SOURCE_OVERRIDES + (".env",)
    return (STAGE_FILES + tuple(name for name in optional
                                if (folder / name).exists() or (folder / name).is_symlink())
            + tuple(extra_files(folder)))


def _copy_staged(stage: Path, target: Path, name: str) -> None:
    """Copy one staged file, creating its folders; the mode of the person's own files is kept (no special bits)."""
    destination = target / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(stage / name, destination)
    destination.chmod((stage / name).stat().st_mode & 0o777)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _safe_to_remove_prepared(directory: Path, expected_manifest: dict, hashes: dict) -> bool:
    """Only roll back an unchanged filesystem-only project from this attempt."""
    from app_manifest import validate_manifest
    required = set(STAGE_FILES) | {".env", ".melsankel-state.json"}
    if directory.is_symlink() or not directory.is_dir():
        return False
    try:
        if not required.issubset(hashes):
            return False
        present = set()
        for current, folders, names in os.walk(directory):
            for item in (*folders, *names):
                if (Path(current) / item).is_symlink():
                    return False
            present.update((Path(current) / name).relative_to(directory).as_posix() for name in names)
        if present != set(hashes):
            return False
        if any(_digest(directory / name) != value
               for name, value in hashes.items()):
            return False
        actual = validate_manifest(json.loads((directory / "manifest.json").read_text(encoding="utf-8")))
        state = json.loads((directory / ".melsankel-state.json").read_text(encoding="utf-8"))
        return actual == expected_manifest and state == {
            "schema_version": 1, "state": "prepared",
            "docker_started": False, "integrated": False,
        }
    except (OSError, ValueError, ManifestError):
        return False


def _promote_no_replace(source: Path, destination: Path) -> None:
    """Atomically publish a project without replacing an existing directory.

    Linux renameat2(RENAME_NOREPLACE) closes the gap between the existence
    check and promotion. No unsafe fallback is allowed on other platforms.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    renameat2 = getattr(libc, "renameat2", None)
    if renameat2 is None:
        raise ManifestError("atomic no-replace rename is unavailable")
    renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p,
                          ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    renameat2.restype = ctypes.c_int
    result = renameat2(-100, os.fsencode(source), -100,
                       os.fsencode(destination), 1)
    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))




def _give_to(folder: Path, owner: tuple[int, int]) -> None:
    """The project belongs to the melSanKel user, like the folders of the core services, so the person can edit it."""
    uid, gid = owner
    for current, folders, names in os.walk(folder):
        for item in (current, *(os.path.join(current, name) for name in (*folders, *names))):
            os.chown(item, uid, gid, follow_symlinks=False)


def install_project(stage: Path, stacks: Path, *, check=check_staged,
                    with_wud=False, owner: tuple[int, int] | None = None) -> dict:
    """Publish a prepared filesystem project; WUD is optional and explicit.

    The registered coordinator enables this only by explicit request.
    The existing filesystem ownership checks protect the managed file; no
    Docker resources or additional deployment rollback steps are introduced.
    """
    stage = Path(stage)
    stacks = Path(stacks)
    if not stacks.is_dir() or stacks.is_symlink():
        raise ManifestError("data folder must exist and must not be a symlink")
    # Capture exactly the staged input before the checker can inspect it.
    if stage.is_symlink() or not stage.is_dir():
        raise ManifestError("staging directory is missing or unsafe")
    if any((stage / name).is_symlink() or not (stage / name).is_file()
           for name in STAGE_FILES):
        raise ManifestError("staging files are incomplete or unsafe")
    if with_wud and ((stage / OVERRIDE_FILENAME).exists() or
                     (stage / OVERRIDE_FILENAME).is_symlink()):
        raise ManifestError(WUD_REASON)
    initial_env = stage / ".env"
    if initial_env.is_symlink() or (initial_env.exists() and not initial_env.is_file()):
        raise ManifestError("staged .env must be a regular file")
    initial_files = staged_files(stage)
    if any((stage / name).is_symlink() or not (stage / name).is_file()
           for name in initial_files):
        raise ManifestError("staging files are incomplete or unsafe")
    initial_hashes = {name: _digest(stage / name) for name in initial_files}
    result = check(stage)
    if (staged_files(stage) != initial_files or
            any((stage / name).is_symlink() or not (stage / name).is_file() or
                _digest(stage / name) != initial_hashes[name]
                for name in initial_files)):
        raise ManifestError("staging content changed during preflight")
    if not result["ready"]:
        raise ManifestError("staged application is not ready: " + result["reason"])
    slug = result["slug"]
    # Do not trust a custom check function for filesystem identifiers.
    from app_manifest import validate_manifest
    manifest = validate_manifest(json.loads((stage / "manifest.json").read_text(encoding="utf-8")))
    if slug != manifest["app"]["slug"]:
        raise ManifestError("staged app identifier does not match")
    destination = stacks / slug
    if destination.exists() or destination.is_symlink():
        raise ManifestError("application directory already exists")
    if any(not (stage / name).is_file() or (stage / name).is_symlink() for name in STAGE_FILES):
        raise ManifestError("staging files are incomplete or unsafe")

    env_source = stage / ".env"
    if env_source.is_symlink() or (env_source.exists() and not env_source.is_file()):
        raise ManifestError("staged .env must be a regular file")
    copied_files = staged_files(stage)
    if copied_files != initial_files or any(
            (stage / name).is_symlink() or not (stage / name).is_file()
            for name in copied_files):
        raise ManifestError("staging content changed during preflight")
    expected_hashes = {name: _digest(stage / name) for name in copied_files}
    if expected_hashes != initial_hashes:
        raise ManifestError("staging content changed during preflight")
    # Fail before any filesystem mutation if the source itself is unsafe.
    if stage.is_symlink() or not stage.is_dir():
        raise ManifestError("staging directory is missing or unsafe")
    if any((stage / name).is_symlink() for name in STAGE_FILES):
        raise ManifestError("staging files must not be symlinks")
    if manifest != validate_manifest(json.loads((stage / "manifest.json").read_text(encoding="utf-8"))):
        raise ManifestError("manifest changed during preflight")
    temp = Path(tempfile.mkdtemp(prefix=".mlsk-install-", dir=stacks))
    try:
        for name in copied_files:
            if (stage / name).is_symlink() or _digest(stage / name) != expected_hashes[name]:
                raise ManifestError("staging content changed during preparation")
            _copy_staged(stage, temp, name)
            if _digest(temp / name) != expected_hashes[name]:
                raise ManifestError("copied staging content does not match validated input")
        # The normal mlsk Compose wrapper requires an .env file.
        if ".env" not in copied_files:
            (temp / ".env").write_text("", encoding="utf-8")
        (temp / ".env").chmod(0o600)
        if with_wud:
            if not manifest["integrations"]["wud"]:
                raise ManifestError("WUD integration is not enabled")
            # The existing generator and Docker Compose must both accept
            # the final, copied configuration before atomic publication.
            prepare_wud_layer(temp, project_dir=destination)
        # Explicit state makes it impossible to mistake this phase for deployment.
        (temp / ".melsankel-state.json").write_text(
            json.dumps({"schema_version": 1, "state": "prepared",
                        "docker_started": False, "integrated": False}, indent=2) + "\n",
            encoding="utf-8")
        if destination.exists() or destination.is_symlink():
            raise ManifestError("application directory was created concurrently")
        # Check inputs once more immediately before atomic publication.
        if (staged_files(stage) != copied_files or
                (with_wud and ((stage / OVERRIDE_FILENAME).exists() or
                               (stage / OVERRIDE_FILENAME).is_symlink())) or
                any((stage / name).is_symlink() or
                    not (stage / name).is_file() or
                    _digest(stage / name) != expected_hashes[name]
                    for name in copied_files)):
            raise ManifestError("staging content changed before publication")
        recorded = set(copied_files) | {".env", ".melsankel-state.json"}
        if with_wud:
            recorded.add(OVERRIDE_FILENAME)
        published_hashes = {name: _digest(temp / name)
                            for name in recorded}
        if owner is not None and os.geteuid() == 0:
            _give_to(temp, owner)
        _promote_no_replace(temp, destination)
        return {"slug": slug, "path": str(destination), "state": "prepared",
                "docker_started": False, "integrated": False,
                "_rollback_file_hashes": published_hashes}
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def prepare_registered(stage: Path, stacks: Path, *, check=check_staged,
                       with_wud=False, owner: tuple[int, int] | None = None) -> dict:
    """Prepare a previously saved user app; never create Docker resources.

    Caller must hold melSanKel's global operation lock. The optional WUD
    layer is generated from the verified copied files before publication.
    The default keeps existing registered and batch preparation unchanged.
    """
    from app_registry import read_user_apps, set_deployment
    from app_manifest import validate_manifest
    stacks = Path(stacks)
    stage = Path(stage)
    manifest_path = stage / "manifest.json"
    if not stage.is_dir() or stage.is_symlink() or manifest_path.is_symlink() or not manifest_path.is_file():
        raise ManifestError("staged manifest path is missing or unsafe")
    source = validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
    slug = source["app"]["slug"]
    if with_wud and not source["integrations"]["wud"]:
        raise ManifestError("WUD integration is not enabled")
    if with_wud and ((stage / OVERRIDE_FILENAME).exists() or
                     (stage / OVERRIDE_FILENAME).is_symlink()):
        raise ManifestError(WUD_REASON)
    records = [item for item in read_user_apps(stacks)
               if item["entry"]["slug"] == slug]
    if len(records) != 1:
        raise ManifestError("save application configuration before preparing it")
    if records[0]["manifest"] != source:
        raise ManifestError("staged manifest differs from saved configuration")
    if records[0]["entry"].get("deployment", "saved") != "saved":
        raise ManifestError("only saved applications can be prepared")
    from app_transaction import incomplete
    if incomplete(stacks, slug):
        raise ManifestError("incomplete application transaction requires recovery")
    # Bind preflight to the exact staged bytes, including optional secrets.
    initial_files = staged_files(stage)
    if any((stage / name).is_symlink() or not (stage / name).is_file()
           for name in initial_files) or (stage / ".env").is_symlink():
        raise ManifestError("staging files are missing or unsafe")
    initial_hashes = {name: _digest(stage / name) for name in initial_files}
    # The preflight is completed before any project is published.
    result = check(stage)
    if not result.get("ready") or result.get("slug") != slug:
        raise ManifestError(explain(result))
    # A read-only checker must not silently change the saved manifest.
    if (manifest_path.is_symlink() or
            validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8"))) != source):
        raise ManifestError("staged manifest changed during preflight")
    if (initial_files != staged_files(stage) or
            any((stage / name).is_symlink() or _digest(stage / name) != initial_hashes[name]
                for name in initial_files)):
        raise ManifestError("staging content changed during preflight")
    from app_transaction import begin, mark, finish, STEPS, require_recovery
    begin(stacks, slug)
    destination = stacks / slug
    published_by_this_attempt = False
    try:
        mark(stacks, slug, "project", "running")
        prepared = install_project(stage, stacks, check=lambda _: result,
                                   with_wud=with_wud, owner=owner)
        published_by_this_attempt = True
        mark(stacks, slug, "project", "done")
        for step in STEPS:
            if step != "project":
                mark(stacks, slug, step, "skipped")
        # State changes are last, after the project has been prepared.
        set_deployment(stacks, slug, "prepared")
        finish(stacks, slug)
        prepared.pop("_rollback_file_hashes", None)
        return prepared
    except Exception:
        # Safe removal only when the published project belongs to this
        # transaction. Never touch a pre-existing project or volume.
        try:
            if published_by_this_attempt and destination.is_dir() and not destination.is_symlink():
                if _safe_to_remove_prepared(destination, source, prepared["_rollback_file_hashes"]):
                    # Unknown files or modified runtime state must not be deleted.
                    shutil.rmtree(destination)
            from app_registry import restore_saved_after_failed_prepare
            restore_saved_after_failed_prepare(stacks, slug)
            if (not published_by_this_attempt or
                    (not destination.exists() and not destination.is_symlink())):
                # An existing third-party path was never owned by this attempt.
                # Mark rollback completed only after registry reconciliation.
                from app_transaction import mark_rolled_back
                mark_rolled_back(stacks, slug)
            else:
                require_recovery(stacks, slug)
        except Exception:
            try:
                require_recovery(stacks, slug)
            except Exception:
                pass
        raise
