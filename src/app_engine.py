"""Deploy, remove and recover user applications.

Orchestration only: every effect on the machine goes through a `host` object
(Docker, Nginx Proxy Manager, DNS, Homepage, Uptime Kuma), so the logic and its
rollback can be tested without any of them. A journal in `_lab/app-transactions`
records what an operation is about to create; recovery removes only those
resources and nothing else. The user's own Compose files are never written.
"""
from __future__ import annotations

import difflib
import json
import os
import shutil
from pathlib import Path

import app_registry
import app_transaction as journal
import history
from app_generate_autokuma import render_autokuma_monitor
from app_generate_wud import OVERRIDE_FILENAME


class EngineError(RuntimeError):
    """A user-facing reason; the text is shown as it is, the commands that help stand below it."""

    def __init__(self, message, *commands, log=()):
        super().__init__(message)
        self.commands = commands
        self.log = list(log)  # the last lines of an application that did not start: afterwards its containers are gone

    def reason(self) -> list[str]:
        """What to show, line by line: the text, and below it what the application said last."""
        return [*str(self).split("\n"), *(["Its last lines:", "", *("  " + line for line in self.log)] if self.log else [])]


# Then the reason, on the next line.
UNDONE = "{} could not be started. What was started is undone, its folder stays."


def _record(root: Path, slug: str) -> dict:
    for item in app_registry.read_user_apps(root):
        if item["entry"]["slug"] == slug:
            return item
    known = sorted(item["entry"]["slug"] for item in app_registry.read_user_apps(root))
    near = difflib.get_close_matches(slug.lower(), known, n=1, cutoff=0.6)
    raise EngineError(f"There is no application '{slug}'. " + ("Did you mean this one?" if near else "Look at your applications:"),
                      *(near or ("mlsk app list",)))


def _monitor_file(root: Path, slug: str) -> Path:
    return Path(root) / "autokuma" / "monitors" / (slug + ".json")


def _delete_monitor(root: Path, slug: str, name: str, host, warnings: list) -> None:
    """Delete the monitor of an application in Uptime Kuma and its AutoKuma file; a failure is only a warning."""
    path = _monitor_file(root, slug)
    if not path.is_file() or path.is_symlink():
        return
    name_of_monitor = _safe(lambda: json.loads(path.read_text()).get("name", name), name)
    if not _safe(lambda: host.delete_monitor(slug), False):
        warnings.append('The monitor "' + name_of_monitor + '" could not be deleted in Uptime Kuma. It is paused there, delete it by hand.')
    path.unlink(missing_ok=True)


def _web(record: dict) -> bool:
    return bool(record["manifest"]["web"]["enabled"])


def _wants(record: dict, name: str) -> bool:
    return bool(record["manifest"]["integrations"].get(name))


def _owned_forward(name: str, slug: str, known=()) -> bool:
    """A proxy host belongs to this application when it points at one of its containers."""
    project = app_registry.project_name(slug)
    return name == slug or name == project or name.startswith(project + "-") or name in known


def _step(root, slug, step, action):
    journal.mark(root, slug, step, "running")
    try:
        result = action()
    except BaseException:
        journal.mark(root, slug, step, "failed")
        raise
    journal.mark(root, slug, step, "done")
    return result


def _skip(root, slug, step):
    journal.mark(root, slug, step, "skipped")


def _undo(root: Path, slug: str, record: dict, host, created: dict, *, names=()) -> list[str]:
    """Reverse what the journal says was created, newest first. Idempotent."""
    problems = []

    def attempt(label, action):
        try:
            action()
        except Exception as error:  # keep going: report everything that is left over
            problems.append(label + " (" + type(error).__name__ + ")")

    hostname = record["entry"].get("hostname", "")
    if created.get("monitor"):
        def drop_monitor():
            host.monitor(slug, False)
            path = _monitor_file(root, slug)
            if path.is_file() and not path.is_symlink():
                path.unlink()
        attempt("Uptime Kuma monitor", drop_monitor)
    if created.get("homepage"):
        attempt("Homepage entry", lambda: host.homepage_remove(slug))
    if created.get("npm") and hostname:
        def drop_proxy():
            found = host.proxy_host(hostname)
            if found and _owned_forward(found.get("forward_host", ""), slug, names):
                host.delete_proxy_host(found["id"])
        attempt("proxy host", drop_proxy)
    if created.get("started"):
        attempt("containers", lambda: host.down(slug, volumes=False))
    if created.get("registry"):
        attempt("registry", lambda: app_registry.set_deployment(root, slug, "prepared"))
    return problems


def deploy(root: Path, slug: str, host) -> dict:
    """Make a prepared application a running part of the lab, or undo everything.

    Returns {"warnings": [...], "address": ...}. Raises EngineError with a reason.
    """
    root = Path(root)
    record = _record(root, slug)
    entry, name = record["entry"], record["entry"]["name"]
    if entry.get("deployment") == "deployed":
        raise EngineError(name + " is installed already. Look at it with:", "mlsk app list")
    if entry.get("deployment") != "prepared":
        raise EngineError(name + " is not prepared yet.")  # the command prepares it first
    folder = root / slug
    if folder.is_symlink() or not (folder / "compose.yaml").is_file():
        raise EngineError("The folder of " + name + " is missing: " + str(folder))
    if _wants(record, "wud") and not (folder / OVERRIDE_FILENAME).is_file():
        raise EngineError("The file " + OVERRIDE_FILENAME + " is missing in the folder of " + name + ". Add the application again with:", "sudo mlsk app wizard")
    if journal.incomplete(root, slug):
        raise EngineError(name + " was interrupted while it was installed. Undo that first:", "sudo mlsk app recover " + slug)
    if host.containers(slug):
        raise EngineError("Docker already has containers of a project " + slug + ". Remove them first, or add the application under another short name.")
    hostname = entry.get("hostname", "")
    web = _web(record)
    npm_before = host.proxy_host(hostname) if (web and _wants(record, "npm") and hostname) else None
    if npm_before is not None and not _owned_forward(npm_before.get("forward_host", ""), slug):
        raise EngineError("The address " + hostname + " is already used in Nginx Proxy Manager. "
                          "Remove it there first, or add the application with another address.")
    warnings: list[str] = []
    journal.begin(root, slug)
    try:
        _step(root, slug, "project", lambda: None)

        # Monitor file first: `start` switches it on together with the containers.
        monitor_dir = root / "autokuma" / "monitors"
        if web and _wants(record, "kuma") and monitor_dir.is_dir():
            path = _monitor_file(root, slug)
            if path.exists() or path.is_symlink():
                raise EngineError("There is already a monitor for " + name + ": " + str(path) + ".")
            journal.record(root, slug, "monitor")
            with path.open("w", encoding="utf-8") as stream:
                app_registry.give_to_owner(stream.fileno(), path)
                stream.write(render_autokuma_monitor(record["manifest"], _domain(record)))
            os.chmod(path, 0o640)
            kuma = True
        else:
            kuma = False

        journal.record(root, slug, "registry")
        app_registry.set_deployment(root, slug, "deployed")

        def run():
            journal.record(root, slug, "started")
            if npm_before is None and web and _wants(record, "npm"):
                journal.record(root, slug, "npm")
            if web and _wants(record, "homepage") and not host.homepage_has(slug):
                journal.record(root, slug, "homepage")
            try:
                host.start(slug)
                failed = None
            except Exception as error:
                failed = error
            running = _safe(lambda: host.is_running(slug), False)
            if running and not failed:
                return
            said = _safe(lambda: host.last_lines(slug), [])
            if failed and not said:  # it never came so far: the reason is what Docker answered
                raise failed
            raise EngineError(name + (" started, but it is not ready." if running else " started, but stopped again.")
                              + " Check its settings in compose.yaml and .env.", log=said) from failed
        _step(root, slug, "docker", run)

        if web and _wants(record, "dns"):
            _step(root, slug, "dns", lambda: _need(host.dns_resolves(hostname),
                                                   hostname + " does not resolve to this server."))
        else:
            _skip(root, slug, "dns")

        if web and _wants(record, "npm"):
            def proxy():
                found = host.proxy_host(hostname)
                if found is None:
                    host.proxy_sync()
                    found = host.proxy_host(hostname)
                _need(found is not None, hostname + " could not be added in Nginx Proxy Manager.")
                return found
            found = _step(root, slug, "npm", proxy)
            if _wants(record, "https"):
                _step(root, slug, "certificate", lambda: _need(
                    bool(found.get("certificate_id")), hostname + " has no certificate."))
            else:
                _skip(root, slug, "certificate")
        else:
            _skip(root, slug, "npm")
            _skip(root, slug, "certificate")

        if web and _wants(record, "homepage"):
            def page():
                status, reason, _ = host.homepage_sync()
                if status == "refused":
                    warnings.append("Homepage has no link to it, its page was left as it is: " + reason)
            _step(root, slug, "homepage", page)
        else:
            _skip(root, slug, "homepage")

        if kuma:
            _step(root, slug, "kuma", lambda: None)
        else:
            _skip(root, slug, "kuma")
            if not web:
                warnings.append("It has no web page, so Uptime Kuma does not watch it. mlsk watch tells you when it stops or keeps restarting.")
        journal.finish(root, slug)
        history.add("app.started", root=root, id=slug, name=name)
        return {"warnings": warnings, "address": entry.get("url", "")}
    except BaseException as error:
        _fail(root, slug, record, host, error)
        raise


def _domain(record: dict) -> str:
    """The domain of the lab: the address without its subdomain."""
    hostname = record["entry"].get("hostname", "")
    return hostname.split(".", 1)[1] if "." in hostname else ""


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise EngineError(message)


def _fail(root, slug, record, host, error) -> None:
    """Undo a failed deploy; when that is not clean, leave the journal for `mlsk app recover`."""
    created = (journal.read(root, slug) or {}).get("created", {})
    names = _safe(lambda: host.container_names(slug), [])
    problems = _undo(root, slug, record, host, created, names=names)
    if problems:
        journal.require_recovery(root, slug)
        raise EngineError(record["entry"]["name"] + " could not be started, and this is still left of it: "
                          + ", ".join(problems) + ". Undo it with:", "sudo mlsk app recover " + slug) from error
    journal.mark_rolled_back(root, slug)
    if isinstance(error, EngineError):
        raise EngineError(UNDONE.format(record["entry"]["name"]) + "\n" + str(error), *error.commands, log=error.log) from error
    if isinstance(error, (KeyboardInterrupt, SystemExit)):
        return
    raise EngineError(UNDONE.format(record["entry"]["name"]) + "\n" + (str(error) or type(error).__name__), *getattr(error, "commands", ())) from error


def _safe(action, default):
    try:
        return action()
    except Exception:
        return default


def recover(root: Path, slug: str, host) -> list[str]:
    """Finish the undo of an interrupted deploy. Returns what was removed."""
    root = Path(root)
    record = _record(root, slug)
    state = journal.read(root, slug)
    if state is None or state["status"] in ("completed", "rolled-back"):
        raise EngineError("Nothing of " + record["entry"]["name"] + " was interrupted, so there is nothing to undo.")
    created = state.get("created", {})
    names = _safe(lambda: host.container_names(slug), [])
    problems = _undo(root, slug, record, host, created, names=names)
    if problems:
        if state["status"] == "open":
            journal.require_recovery(root, slug)
        raise EngineError("This could not be undone: " + ", ".join(problems) + ". Try it again with:", "sudo mlsk app recover " + slug)
    journal.mark_rolled_back(root, slug)
    return sorted(key for key, value in created.items() if value)


def remove(root: Path, slug: str, host, *, delete_data: bool = False, confirm=None) -> dict:
    """Take an application out of the lab.

    The containers, proxy host, Homepage entry and Uptime Kuma monitor go in both cases.
    Without `delete_data` the folder, data and registry entry stay and the state
    returns to prepared. With it the folder and the registry entry go too, but
    only after `confirm()` returns the application name typed by the person.
    """
    root = Path(root)
    record = _record(root, slug)
    entry, name = record["entry"], record["entry"]["name"]
    state = entry.get("deployment")
    if journal.incomplete(root, slug):
        raise EngineError(name + " was interrupted while it was installed. Undo that first:", "sudo mlsk app recover " + slug)
    if delete_data:
        typed = confirm() if confirm else None
        if typed != name:
            raise EngineError("The name did not match. Nothing was removed.")
    elif state != "deployed":
        raise EngineError(name + " is not running, only its folder is still there. Delete it with all its data:",
                          "sudo mlsk app remove " + slug + " --delete-data")
    warnings: list[str] = []
    hostname = entry.get("hostname", "")
    if state == "deployed":
        # Every step is safe to repeat; the state flips to prepared only at the very end.
        names = _safe(lambda: host.container_names(slug), [])
        try:
            host.monitor(slug, False)
            _delete_monitor(root, slug, name, host, warnings)
            if _web(record) and _wants(record, "homepage"):
                host.homepage_remove(slug)
            if _web(record) and _wants(record, "npm") and hostname:
                found = host.proxy_host(hostname)
                if found and _owned_forward(found.get("forward_host", ""), slug, names):
                    host.delete_proxy_host(found["id"])
                elif found:
                    warnings.append("The address " + hostname + " in Nginx Proxy Manager was not made by melSanKel and stays.")
            host.down(slug, volumes=delete_data)
            app_registry.set_deployment(root, slug, "prepared")
        except Exception as error:
            raise EngineError(name + " was removed only in part.\n" + (str(error) or type(error).__name__) + "\nTry it again with:",
                              "sudo mlsk app remove " + slug) from error
    if delete_data:
        # A monitor file that is still there (a remove by an earlier version left it) goes now, whatever the state is.
        _delete_monitor(root, slug, name, host, warnings)
        folder = root / slug
        if folder.is_symlink():
            raise EngineError("The folder of " + name + " is a link, so it was not deleted.")
        if folder.is_dir():
            shutil.rmtree(folder)
        app_registry.unregister(root, slug)
        for leftover in (root / "_lab" / "app-drafts" / slug,):
            if leftover.is_dir() and not leftover.is_symlink():
                shutil.rmtree(leftover)
        history.add("app.removed", root=root, id=slug, name=name, deleted=True)
        return {"warnings": warnings, "deleted": True}
    history.add("app.removed", root=root, id=slug, name=name, deleted=False)
    return {"warnings": warnings, "deleted": False}
