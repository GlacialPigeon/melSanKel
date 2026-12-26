"""What `mlsk uninstall` does with the applications added through the App Manager (4.9, D15).

They are stopped and taken out of Nginx Proxy Manager, Homepage and Uptime Kuma before the core services go,
because those need to run for that. The folders stay, unless the person chooses to delete them: one question,
the default keeps everything, and each deletion needs the name of the application typed. The register of the
applications (`_lab`) is removed with everything else; `mlsk app adopt` registers a folder again.

Every effect goes through app_engine.remove, the same path as `mlsk app remove`. `host` is the machine as the
engine sees it (cli.services.LabHost); it is made only when there is something to remove.
"""
from __future__ import annotations

from pathlib import Path

import app_engine
import app_registry
from terminal_format import output as print

REMOVABLE = ("prepared", "deployed")


def listing(root: Path, storage_available: bool = True) -> list[dict]:
    """[{slug, name, state}] of the applications that have a folder: prepared and deployed ones."""
    if not storage_available:
        return []
    try:
        return [{"slug": item["entry"]["slug"], "name": item["entry"]["name"], "state": item["entry"]["deployment"]}
                for item in app_registry.read_user_apps(Path(root))
                if item["entry"].get("deployment") in REMOVABLE]
    except Exception:
        return []


def names(apps: list[dict]) -> list[str]:
    return [item["name"] for item in apps]


def preview_lines(apps: list[dict], docker_ours: bool) -> list[str]:
    """What the preview says about the applications (plain text; the caller colours it)."""
    if not apps:
        return []
    running = [item for item in apps if item["state"] == "deployed"]
    one = len(apps) == 1
    lines = [' and '.join(filter(None, [', '.join(names(apps)[:-1]), names(apps)[-1]])) + (" is " if one else " are ") + ("stopped first" if running else "not running")
             + ". You are asked whether " + ("its folder stays." if one else "their folders stay.")]
    if docker_ours:
        lines.append("What " + ("it keeps" if one else "they keep") + " in Docker volumes is deleted with Docker.")
    return lines


def ask_data(apps: list[dict], pick, type_name) -> set[str]:
    """The one question about data. Returns the slugs whose folder and data are deleted (empty by default).

    `pick()` returns "1" or "2"; `type_name(name)` returns what the person typed for one application.
    A name that does not match keeps that application's data; it never stops the removal.
    """
    if not apps:
        return set()
    print("\n  What happens to the folders and data of the applications you added?\n")
    print("  [1] Keep them (recommended)")
    print("  [2] Delete them, each one after I type its name\n")
    if pick() != "2":
        return set()
    chosen = set()
    for item in apps:
        if type_name(item["name"]) == item["name"]:
            chosen.add(item["slug"])
        else:
            print(f"  {item['name']} stays, its name was not typed.")
    return chosen


def default_host():
    """The real machine. Imported here because the CLI is not needed for a preview."""
    import cli.base as base
    base.apply_runtime()
    import cli.services as services
    return services.LabHost()


def remove_all(root: Path, apps: list[dict], delete: set[str], *, host=None, lock=None) -> list[dict]:
    """Stop and deregister every application. One result per application; the first failure stops the rest.

    A deployed application is stopped and taken out of NPM, Homepage and Kuma. With `delete` its folder, volumes
    and registry entry go as well. A prepared one has nothing running: only a deletion does anything.
    """
    if not apps:
        return []
    if lock is None:
        import backup_manager
        lock = backup_manager.operation_lock
    results = []
    machine = host
    with lock():
        for item in apps:
            slug, name = item["slug"], item["name"]
            wanted = slug in delete
            if item["state"] == "prepared" and not wanted:
                results.append({"app": slug, "status": "KEPT", "detail": "not running, nothing to stop"})
                continue
            try:
                machine = machine or default_host()
                outcome = app_engine.remove(Path(root), slug, machine, delete_data=wanted, confirm=lambda n=name: n)
            except (app_engine.EngineError, OSError, RuntimeError) as error:
                results.append({"app": slug, "status": "FAILED", "detail": " ".join([str(error), *getattr(error, "commands", ())])})
                return results
            status = "REMOVED_WITH_DATA" if outcome["deleted"] else "STOPPED"
            results.append({"app": slug, "status": status, "detail": " ".join(outcome["warnings"])})
    return results


def reuse_note(root: Path, apps: list[dict], delete: set[str]) -> str | None:
    """The hint at the end: which folders are still there and how to use them again."""
    kept = [item for item in apps if item["slug"] not in delete]
    if not kept:
        return None
    return (f"Your applications: {', '.join(item['name'] for item in kept)} {'is' if len(kept) == 1 else 'are'} still in {root}. After a new "
            "installation take each one back with sudo mlsk app adopt NAME and start it with sudo mlsk app deploy NAME.")
