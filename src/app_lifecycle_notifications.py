"""App Manager lifecycle notifications for successful user-triggered commands.

Only deployed user apps with notifications enabled are eligible. The normal
start/stop/restart implementations are unchanged, as are WUD, Uptime Kuma
and Watch notifications. Status probes and notification delivery must not
alter the result of an otherwise successful application operation.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import app_registry
import notifications

MESSAGES = {
    "start": ("Started: ", "Application started successfully."),
    "stop": ("Stopped: ", "Application stopped successfully."),
    "restart": ("Restarted: ", "Application restarted successfully."),
}


def _enabled_name(root: Path, slug: str) -> str | None:
    """Resolve a confirmed deployed App Manager app, not a core service or draft."""
    try:
        for record in app_registry.read_user_apps(Path(root)):
            entry = record["entry"]
            if entry["slug"] != slug:
                continue
            if (entry.get("deployment") != "deployed" or
                    record["manifest"]["integrations"]["notifications"] is not True):
                return None
            name = entry.get("name")
            return name if isinstance(name, str) and name.strip() else None
    except Exception:
        # A registry read failure must not interfere with Docker commands.
        return None
    return None


def _running(check: Callable[[str], bool], slug: str) -> bool | None:
    try:
        state = check(slug)
        return state if type(state) is bool else None
    except Exception:
        # Never claim a state change if Docker's state could not be read.
        return None


def run_command(root: Path, slug: str, operation: str,
                execute: Callable[[str], object],
                is_running: Callable[[str], bool], *,
                notifier: Callable | None = None) -> object:
    """Run the original CLI action; notify only after a verified successful result.

    STARTED: stopped before, running after.
    STOPPED: running before, stopped after.
    RESTARTED: running before and after a successful restart command.

    No notifications on repeated start/stop, failed commands, core apps,
    saved/prepared drafts, disabled notification integrations or unknown state.
    Existing delivery handles chosen ntfy/Telegram channels and error logging.
    """
    if operation not in MESSAGES:
        raise ValueError("unsupported application lifecycle operation")
    app_name = _enabled_name(root, slug)
    before = _running(is_running, slug) if app_name else None

    result = execute(slug)

    if not app_name or before is None:
        return result
    after = _running(is_running, slug)
    transitioned = {
        "start": before is False and after is True,
        "stop": before is True and after is False,
        "restart": before is True and after is True,
    }[operation]
    if transitioned:
        prefix, body = MESSAGES[operation]
        try:
            sender = notifier if notifier is not None else notifications.notify
            sender("info", prefix + app_name, body, strict=False)
        except Exception:
            # Sending is best-effort at runtime. The preflight independently
            # requires functional selected channels before deployment.
            pass
    return result
