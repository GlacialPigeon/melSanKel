#!/usr/bin/env python3
"""melSanKel write-ahead system change journal.

This file intentionally uses only the Python standard library.
It records exact previous contents and fingerprints of managed system files.
No credentials are logged; file backups remain root-only.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import packages

STATE = Path("/var/lib/melsankel")
JOURNAL = STATE / "changes.jsonl"
SNAPSHOTS = STATE / "original-configs"
MANAGED_ROOT = Path("/opt/stacks")
try:
    from setup_config import load
    MANAGED_ROOT=Path(load(allow_stale=True)['paths']['stacks_dir']).resolve()
except FileNotFoundError:
    pass


# Folders the installation can create outside its own data folder. They are recorded BEFORE the step that may
# create them, so the removal deletes only a folder that did not exist before (U8, U14). The value says how it goes:
# a cache folder with everything in it, or only when it is empty.
CREATED_DIRS = {"/root/.npm": "tree", "/etc/docker": "empty", "/etc/containerd": "empty",
                "/etc/systemd/system/docker.service.d": "empty",
                "/etc/systemd/system/containerd.service.d": "empty",
                "/etc/NetworkManager/conf.d": "empty"}
APT_PENDING = STATE / "apt-before.json"


def _root() -> None:
    if os.geteuid() != 0:
        raise PermissionError("Changing the system journal requires sudo.")


def _prepare() -> None:
    _root()
    for directory in (STATE, SNAPSHOTS):
        if directory.is_symlink():
            raise RuntimeError("Journal directory must not be a symbolic link.")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.chmod(0o700)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _events() -> list[dict]:
    if not JOURNAL.exists():
        return []
    if JOURNAL.is_symlink():
        raise RuntimeError("Invalid change journal.")
    records = []
    for lineno, line in enumerate(JOURNAL.read_text().splitlines(), 1):
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Corrupt journal, line {lineno}.") from exc
    return records


def _append(item: dict) -> None:
    _prepare()
    item = {"when": datetime.datetime.now(datetime.timezone.utc).isoformat(), **item}
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(JOURNAL, flags, 0o600)
    try:
        with os.fdopen(fd, "a", encoding="utf-8") as out:
            out.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        raise


def _absolute(path: str) -> Path:
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts:
        raise ValueError("Expected an absolute path without '..'.")
    if p.is_symlink():
        raise ValueError("Symbolic links are not supported.")
    return p


def _effective(events: list[dict]) -> list[dict]:
    """The events without the file records that were undone by `file_rolled_back`."""
    kept: list[dict] = []
    for e in events:
        if e.get("kind") == "file_rolled_back":
            kept = [x for x in kept if not (x.get("kind") in ("file_before", "file_after") and x.get("path") == e.get("path"))]
        else:
            kept.append(e)
    return kept


def _born(path: Path) -> int:
    """When the folder was made, in seconds; 0 when the file system does not know it. It never changes, also when the folder is renamed."""
    try:
        return int(subprocess.run(["stat", "-c", "%W", "--", str(path)], capture_output=True, text=True, check=True, timeout=30).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def _identity(path: Path) -> dict:
    found = path.stat()
    return {"device": found.st_dev, "inode": found.st_ino, "born": _born(path)}


def same_folder(path: Path, seal: dict) -> bool:
    """Whether this is still the folder that was sealed, and not another one in its place.

    The number of the device alone does not say it: with more than one disk the system can give them other names after every start,
    and then every folder would look replaced. What stays is the number of the folder on its disk and the time when it was made."""
    found = path.stat()
    if found.st_ino != seal["inode"]:
        return False
    if found.st_dev == seal["device"]:
        return True
    born = _born(path)
    if seal.get("born"):
        return born == seal["born"]
    try:  # a seal from before the time was written: the folder was made before it was sealed
        return 0 < born <= datetime.datetime.fromisoformat(seal["when"]).timestamp() + 1
    except (KeyError, ValueError):
        return False


def not_recognised(events: list[dict]) -> list[str]:
    """The folders that are there, but are not the ones that were sealed."""
    seals = {e["path"]: e for e in events if e.get("kind") == "managed_dir_sealed"}
    return [Path(path).name for path, seal in seals.items() if Path(path).is_dir() and not same_folder(Path(path), seal)]


def _event_for(path: Path, kind: str) -> dict | None:
    return next((e for e in _effective(_events()) if e.get("kind") == kind and e.get("path") == str(path)), None)


def rollback_file(path: str) -> None:
    """The change of a new file was undone by the installer itself (the file is gone again).

    Only valid for a file that did not exist before. The earlier records of the file no longer count,
    so neither uninstall nor a later attempt sees a half-finished change.
    """
    _prepare()
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts:
        raise ValueError("Expected an absolute path without '..'.")
    if p.exists() or p.is_symlink():
        raise ValueError("The file still exists, so its change was not undone.")
    before = _event_for(p, "file_before")
    if before is None or before.get("existed"):
        raise ValueError("Only a file that was new can be recorded as rolled back.")
    _append({"kind": "file_rolled_back", "path": str(p)})


def before_file(path: str) -> None:
    """Record previous state BEFORE the first change. Never overwrite the snapshot."""
    _prepare()
    p = _absolute(path)
    if _event_for(p, "file_before"):
        return
    existed = p.exists()
    old = {}
    if existed:
        if not p.is_file():
            raise ValueError("Only regular files may be changed.")
        metadata = p.stat()
        content = p.read_bytes()
        snapshot_id = _digest(str(p).encode())
        target = SNAPSHOTS / snapshot_id
        if target.exists():
            raise RuntimeError("Unexpected existing backup.")
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        old = {"snapshot": snapshot_id, "sha256": _digest(content),
               "mode": stat.S_IMODE(metadata.st_mode),
               "uid": metadata.st_uid, "gid": metadata.st_gid}
    _append({"kind": "file_before", "path": str(p), "existed": existed, **old})


def after_file(path: str) -> None:
    """Seal expected result. Uninstall refuses to overwrite later user edits."""
    _prepare()
    p = _absolute(path)
    if not _event_for(p, "file_before"):
        raise ValueError("No previous file snapshot.")
    if not p.is_file():
        raise ValueError("Recorded file does not exist.")
    _append({"kind": "file_after", "path": str(p), "sha256": _digest(p.read_bytes())})


def record_bitwarden_cli(status: str) -> None:
    if status not in ("planned","applied"):
        raise ValueError("Invalid CLI package state.")
    _append({"kind":"bitwarden_cli","status":status,"initially_absent":True})


def record_forwarding(previous: str, status: str) -> None:
    """Record the live IPv4 forwarding state before and after sysctl change."""
    if previous not in ("0","1") or status not in ("planned","applied"):
        raise ValueError("Invalid sysctl state.")
    prior=next((e for e in _events() if e.get("kind")=="ip_forward"),None)
    _append({"kind":"ip_forward","original":prior["original"] if prior else previous,
             "status":status})


def record_kernel_options(path: str, options: list, status: str) -> None:
    """Record the options added to the boot line, before and after the change. The file itself is not kept: the removal
    takes out only these options (src/raspberry_pi.py)."""
    if status not in ("planned", "applied") or not options:
        raise ValueError("Invalid kernel options state.")
    _append({"kind": "kernel_options", "path": path, "added": list(options), "status": status})


def record_created_dir(path: str) -> None:
    """Record whether a folder exists BEFORE a step that may create it. The first record of a path counts."""
    _prepare()
    p = Path(path)
    if str(p) not in CREATED_DIRS:
        raise ValueError("This folder is not one the installation tracks.")
    if any(e.get("kind") == "dir_before" and e.get("path") == str(p) for e in _events()):
        return
    _append({"kind": "dir_before", "path": str(p), "existed": p.exists() or p.is_symlink(),
             "remove": CREATED_DIRS[str(p)]})


def created_dirs(events: list[dict] | None = None) -> list[tuple[str, str]]:
    """(path, how) of every tracked folder that did not exist before the installation."""
    events = _events() if events is None else events
    found: dict[str, str] = {}
    for e in events:
        if e.get("kind") == "dir_before" and e.get("path") in CREATED_DIRS and e["path"] not in found:
            if e.get("existed") is False:
                found[e["path"]] = CREATED_DIRS[e["path"]]
            else:
                found[e["path"]] = ""
    return [(path, how) for path, how in found.items() if how]


def record_tailscale_prefs(prefs: dict) -> None:
    """The two Tailscale settings melSanKel changes, as they were before (U4). Nothing else of the prefs is kept."""
    if any(e.get("kind") == "tailscale_prefs" for e in _events()):
        return
    routes = prefs.get("AdvertiseRoutes") or []
    if not isinstance(routes, list) or not all(isinstance(r, str) and len(r) < 64 for r in routes):
        raise ValueError("Unexpected Tailscale settings.")
    dns = prefs.get("CorpDNS")
    _append({"kind": "tailscale_prefs", "advertise_routes": routes,
             "accept_dns": dns if isinstance(dns, bool) else None})


def _apt_snapshot() -> tuple[set, set]:
    """(installed packages, packages marked as manually installed) right now."""
    listed = subprocess.run(packages.LIST, capture_output=True, text=True, check=False)
    installed = set(packages.versions(listed.stdout))
    marked = subprocess.run(packages.MANUAL, capture_output=True, text=True, check=False)
    return installed, set(marked.stdout.split())


def apt_before() -> None:
    """Before an apt run: the first call keeps the state before any package was touched (U2, R16)."""
    _prepare()
    if APT_PENDING.exists():
        apt_after()  # A run that did not finish still counts.
    installed, manual = _apt_snapshot()
    if not any(e.get("kind") == "apt_baseline" for e in _events()):
        _append({"kind": "apt_baseline", "installed": sorted(installed), "manual": sorted(manual)})
    APT_PENDING.write_text(json.dumps({"installed": sorted(installed), "manual": sorted(manual)}))
    APT_PENDING.chmod(0o600)


def apt_after() -> None:
    """After an apt run: the packages it added and the packages it only marked as manual."""
    _prepare()
    if not APT_PENDING.exists():
        return
    before = json.loads(APT_PENDING.read_text())
    installed, manual = _apt_snapshot()
    was = set(before["installed"])
    added = sorted(installed - was)
    marked = sorted(p for p in installed & was if p not in set(before["manual"]) and p in manual)
    if added or marked:
        _append({"kind": "apt_changes", "added": added, "newly_manual": marked})
    APT_PENDING.unlink()


def apt_extras(events: list[dict] | None = None) -> tuple[list[str], list[str]]:
    """(packages the apt runs pulled in, packages apt only marked as manual) according to the journal."""
    events = _events() if events is None else events
    added: set[str] = set()
    marked: set[str] = set()
    for e in events:
        if e.get("kind") == "apt_changes":
            added.update(e.get("added", []))
            marked.update(e.get("newly_manual", []))
    return sorted(added), sorted(marked)


def record_network(name: str, status: str) -> None:
    if name != "mlsk_lab" or status not in ("planned", "applied"):
        raise ValueError("Invalid network or state.")
    _append({"kind": "docker_network", "name": name, "status": status})


def record_full_uninstall(storage_uuid: str = "", storage_disposition: str = "removed") -> None:
    if not isinstance(storage_uuid,str) or storage_disposition not in ("removed","unavailable"):
        raise ValueError("Invalid storage identity or disposition.")
    _append({"kind":"full_uninstall","status":"applied","storage_uuid":storage_uuid,
             "storage_disposition":storage_disposition})


def record_group(username: str, group: str, previously_member: bool, status: str = "planned") -> None:
    if status not in ("planned", "applied") or group != "docker":
        raise ValueError("Prohibited user group change.")
    if status == "planned" and any(e.get("kind") == "group_change" and e.get("user") == username
                                  and e.get("group") == group for e in _events()):
        return
    prior = next((e for e in _events() if e.get("kind") == "group_change" and
                  e.get("user") == username and e.get("group") == group), None)
    _append({"kind":"group_change", "user":username, "group":group,
             "previously_member": prior["previously_member"] if prior else previously_member,
             "status":status})


def record_package(package: str, previously_installed: bool, status: str = "planned") -> None:
    if not package or not all(c.isalnum() or c in "+.-" for c in package) or status not in ("planned","applied"):
        raise ValueError("Invalid package or state.")
    existing = [e for e in _events() if e.get("kind") == "package_change" and e.get("package") == package]
    if status == "planned" and existing:
        return
    old = existing[0]["previously_installed"] if existing else previously_installed
    _append({"kind":"package_change","package":package,
             "previously_installed":old, "status":status})


IMAGE_LINE = re.compile(rb"^(\s*image:\s*[\"']?)([^\s\"'@]+)(@sha256:[0-9a-f]{64})?([\"']?\s*)$", re.MULTILINE)


def _compose_shape(data: bytes) -> str:
    """The digest of a Compose file without the versions of its images.

    What's Up Docker writes a new tag into the file when it updates a service. That is no foreign change: the image
    repository and every other line have to stay exactly as they were sealed.
    """
    def repository(match):
        head, slash, name = match.group(2).rpartition(b"/")
        return match.group(1) + head + slash + name.partition(b":")[0] + match.group(4)
    return _digest(IMAGE_LINE.sub(repository, data))


def seal_compose(path: str) -> None:
    """Record exact generated Compose content to prevent foreign compose injection."""
    _prepare()
    p=_absolute(path)
    if p.name != "compose.yaml" or p.parent.parent != MANAGED_ROOT:
        raise ValueError("Compose manifest must be directly inside the managed project.")
    if not p.is_file():
        raise FileNotFoundError(p)
    data=p.read_bytes()
    _append({"kind":"compose_sealed","path":str(p),"sha256":_digest(data),"shape":_compose_shape(data)})


def compose_verified(path: Path) -> bool:
    events = [e for e in _events() if e.get("kind")=="compose_sealed" and e.get("path")==str(path)]
    if not events or not path.is_file() or path.is_symlink():
        return False
    data=path.read_bytes()
    return _digest(data)==events[-1]["sha256"] or _compose_shape(data)==events[-1].get("shape")


def create_stacks_root() -> None:
    """Create /opt/stacks without changing permissions of any existing directory."""
    _prepare()
    p=MANAGED_ROOT
    if p.exists():
        if p.is_symlink() or not p.is_dir():
            raise RuntimeError("The melSanKel data folder exists, but it is not a regular folder.")
        events=_events()
        seals=[e for e in events if e.get("kind")=="root_created" and e.get("path")==str(p)]
        if seals:
            if not same_folder(p,seals[-1]):
                raise RuntimeError("Managed root directory identity changed.")
        return
    if p.parent.is_symlink():
        raise RuntimeError("The parent of the melSanKel data folder is a symbolic link.")
    _append({"kind":"root_create","path":str(p),"status":"planned"})
    p.mkdir(mode=0o755)
    _append({"kind":"root_created","path":str(p),**_identity(p)})


def only_user_data(root: Path) -> bool:
    """The data folder still holds something, and nothing in it was made by the installation: the owner's data, which stays."""
    if root.is_symlink() or not root.is_dir():
        return False
    entries=set(root.iterdir())
    ours={p for e in _events() if e.get("kind") in ("managed_dir","managed_dir_sealed","file_before") and e.get("path")
          for p in (Path(e["path"]),*Path(e["path"]).parents)}
    return bool(entries) and not entries & ours


def record_managed_dir(path: str) -> None:
    _prepare()
    p = _absolute(path)
    if p.exists():
        # Existing user directories can never be claimed retroactively.
        if not _event_for(p, "managed_dir"):
            raise RuntimeError(f"Directory already exists; ownership is unchanged: {p}")
        return
    if p.parent != MANAGED_ROOT or MANAGED_ROOT.is_symlink():
        raise ValueError("Managed directories must be under /opt/stacks/.")
    if _event_for(p, "managed_dir"):
        return
    _append({"kind": "managed_dir", "path": str(p), "status": "planned"})


def reseal_managed_dir(path: str) -> bool:
    """A restore put a new folder in the place of one the installation made: record the new one, with its Compose file.

    False for a folder the installation never recorded (an application you added has its own removal); it is not claimed.
    """
    p = _absolute(path)
    if p.parent != MANAGED_ROOT or not _event_for(p, "managed_dir"):
        return False
    seal_managed_dir(str(p))
    if (p / "compose.yaml").is_file():
        seal_compose(str(p / "compose.yaml"))
    return True


def create_managed_dir(path: str) -> None:
    """Exclusively create and seal a top-level app directory.

    Refuse to claim an existing unsealed directory, including after a crash.
    """
    _prepare()
    p = _absolute(path)
    if p.parent != MANAGED_ROOT or MANAGED_ROOT.is_symlink():
        raise ValueError("Prohibited managed directory path.")
    if p.exists():
        events = _events()
        seals = [e for e in events if e.get("kind")=="managed_dir_sealed" and e.get("path")==str(p)]
        if not seals or p.is_symlink() or not p.is_dir():
            raise RuntimeError(f"Existing directory ownership is unverified: {p}")
        if not same_folder(p, seals[-1]):
            raise RuntimeError(f"Directory identity changed: {p}")
        return
    record_managed_dir(str(p))
    p.mkdir(mode=0o750)
    seal_managed_dir(str(p))


def seal_managed_dir(path: str) -> None:
    _prepare()
    p = _absolute(path)
    if not _event_for(p, "managed_dir"):
        raise RuntimeError("Directory was not recorded before creation.")
    if not p.is_dir() or p.is_symlink():
        raise RuntimeError("Managed directory is missing or is a symbolic link.")
    _append({"kind": "managed_dir_sealed", "path": str(p), **_identity(p)})


def plan() -> list[dict]:
    """Read-only removal plan; individual actions require further verification."""
    events = _effective(_events())
    by_path: dict[str, dict] = {}
    for e in events:
        if e.get("kind") == "file_before":
            by_path.setdefault(e["path"], {"kind": "file", "path": e["path"],
                                           "existed": e["existed"], "before": e})
        elif e.get("kind") == "file_after" and e["path"] in by_path:
            by_path[e["path"]]["after"] = e["sha256"]
    result = []
    for path, entry in by_path.items():
        p = Path(path)
        if not entry.get("after"):
            status = "MANUAL_ACTION_REQUIRED"
        elif not p.is_file() or p.is_symlink():
            status = "MANUAL_ACTION_REQUIRED"
        elif _digest(p.read_bytes()) != entry["after"]:
            status = "PRESERVED_USER_CHANGED"
        else:
            status = "READY_TO_REVERT"
        result.append({"kind": "file", "path": path, "status": status})
    for e in events:
        if e.get("kind") == "managed_dir":
            seals = [x for x in events if x.get("kind")=="managed_dir_sealed" and x.get("path")==e["path"]]
            p = Path(e["path"])
            verified = bool(seals) and p.is_dir() and not p.is_symlink() and same_folder(p, seals[-1])
            result.append({"kind": "managed_dir", "path": e["path"],
                           "status": "REQUIRES_EXPLICIT_DATA_CONFIRMATION" if verified else "PRESERVED_NOT_OWNED"})
        elif e.get("kind") in ("group_change", "package_change", "ip_forward", "kernel_options"):
            # A change is recorded as planned and again as applied: it is one item, not two.
            item = {"kind": e["kind"], "subject": e.get("user", e.get("package", e.get("path"))), "status": "MANUAL_REVIEW"}
            if item not in result:
                result.append(item)
    return result


def restore_files(skip_paths: tuple[str, ...] = ()) -> list[dict]:
    """Conservative rollback of SEALED files only, preserving modified targets."""
    _prepare()
    events = _effective(_events())
    sealed = {e["path"]: e["sha256"] for e in events if e.get("kind") == "file_after"}
    results = []
    seen: set[str] = set()
    for e in reversed(events):
        if e.get("kind") != "file_before" or e["path"] in seen:
            continue
        seen.add(e["path"])
        p = _absolute(e["path"])
        if str(p) in skip_paths:
            results.append({"path": str(p), "result": "PRESERVED_BY_DESIGN"})
            continue
        if e["path"] not in sealed or not p.is_file() or p.is_symlink():
            results.append({"path": str(p), "result": "PRESERVED_NOT_SEALED"})
            continue
        if _digest(p.read_bytes()) != sealed[e["path"]]:
            results.append({"path": str(p), "result": "PRESERVED_USER_CHANGED"})
            continue
        if e["existed"]:
            snapshot = SNAPSHOTS / e["snapshot"]
            content = snapshot.read_bytes()
            if _digest(content) != e["sha256"]:
                raise RuntimeError("Snapshot mismatch. Restore stopped.")
            fd, temp = tempfile.mkstemp(prefix=".melsankel-undo-", dir=p.parent)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(content)
                    out.flush()
                    os.fsync(out.fileno())
                os.chmod(temp, e["mode"])
                os.chown(temp, e["uid"], e["gid"])
                os.replace(temp, p)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
        else:
            p.unlink()
        results.append({"path": str(p), "result": "REVERTED"})
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("file-before", "file-after", "file-rollback", "group",
                                          "package", "package-applied", "group-applied", "seal-compose", "ip-forward", "ip-forward-applied", "bw-cli", "bw-cli-applied", "managed-dir", "create-root", "create-dir", "seal-dir", "network", "plan", "restore-files",
                                          "dir-before", "tailscale-prefs", "apt-before", "apt-after"))
    parser.add_argument("value", nargs="?")
    parser.add_argument("other", nargs="?")
    parser.add_argument("--previous", action="store_true")
    args = parser.parse_args()
    try:
        if args.action in ("plan", "restore-files"):
            result = plan() if args.action == "plan" else restore_files()
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            if args.action not in ("bw-cli", "bw-cli-applied", "tailscale-prefs", "apt-before", "apt-after") and not args.value:
                parser.error("Missing argument.")
            if args.action == "file-before":
                before_file(args.value)
            elif args.action == "file-after":
                after_file(args.value)
            elif args.action == "file-rollback":
                rollback_file(args.value)
            elif args.action == "dir-before":
                record_created_dir(args.value)
            elif args.action == "tailscale-prefs":
                try:
                    prefs = json.load(sys.stdin)
                except ValueError:
                    raise ValueError("The Tailscale settings could not be read.")
                record_tailscale_prefs(prefs if isinstance(prefs, dict) else {})
            elif args.action == "apt-before":
                apt_before()
            elif args.action == "apt-after":
                apt_after()
            elif args.action == "managed-dir":
                record_managed_dir(args.value)
            elif args.action == "create-root":
                if args.value != str(MANAGED_ROOT):
                    raise ValueError("Prohibited root directory path.")
                create_stacks_root()
            elif args.action == "create-dir":
                create_managed_dir(args.value)
            elif args.action == "seal-dir":
                seal_managed_dir(args.value)
            elif args.action == "network":
                record_network(args.value,args.other or "planned")
            elif args.action == "bw-cli":
                record_bitwarden_cli("planned")
            elif args.action == "bw-cli-applied":
                record_bitwarden_cli("applied")
            elif args.action == "ip-forward":
                record_forwarding(args.value,"planned")
            elif args.action == "ip-forward-applied":
                record_forwarding(args.value,"applied")
            elif args.action == "group":
                if not args.other: parser.error("Missing group.")
                record_group(args.value,args.other,args.previous)
            elif args.action == "group-applied":
                if not args.other: parser.error("Missing group.")
                record_group(args.value,args.other,args.previous,"applied")
            elif args.action == "package":
                record_package(args.value,args.previous)
            elif args.action == "package-applied":
                record_package(args.value,args.previous,"applied")
            elif args.action == "seal-compose":
                seal_compose(args.value)
        return 0
    except (OSError, ValueError, RuntimeError, PermissionError) as exc:
        print(f"Journal error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

