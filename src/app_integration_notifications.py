"""Read-only App Manager preflight for existing ntfy and Telegram channels.

Only channels selected in the saved melSanKel configuration are checked.
Reuses the existing ntfy account verifier and the Telegram Bot API request
helper for getMe/getChat. Never publishes, sends a message, changes a channel,
creates a bot, edits files, or grants deployment rights.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Callable

import channels
import notifications
from app_manifest import validate_manifest
from setup_config import load as load_setup

MAX_NTFY_ENV_BYTES = 128 * 1024
MAX_TELEGRAM_RECORD_BYTES = 64 * 1024
_TOKEN_PATTERN = re.compile(r"^([0-9]+):[A-Za-z0-9_-]+$")


def _read_secret(path: Path, limit: int) -> bytes:
    """Read a small, owner-only regular file without following symlinks."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_size > limit or
                info.st_mode & 0o077):
            raise ValueError("unsafe credentials file")
        content = bytearray()
        while len(content) <= limit:
            chunk = os.read(descriptor, min(65536, limit + 1 - len(content)))
            if not chunk:
                break
            content.extend(chunk)
        if len(content) > limit:
            raise ValueError("credentials file is too large")
        return bytes(content)
    finally:
        os.close(descriptor)


def _ntfy_credentials(content: bytes) -> bool:
    """Check only the two fields used by notifications.ntfy_token_valid."""
    required = {"NTFY_PUBLISHER_TOKEN", "NTFY_PUBLISHER_USER"}
    found = {}
    for line in content.decode("utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
            continue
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
            value = json.loads(raw).replace("$", "$")
        elif raw.startswith("'") or raw.endswith("'"):
            if not (raw.startswith("'") and raw.endswith("'")):
                return False
            value = raw[1:-1]
        else:
            value = raw
        if not isinstance(value, str) or not value.strip() or len(value) > 1024:
            return False
        found[key] = value
    return set(found) == required


def _telegram_credentials(content: bytes) -> dict | None:
    """Validate the saved private chat and token without returning them."""
    record = json.loads(content.decode("utf-8"))
    if not isinstance(record, dict):
        return None
    token = record.get("token")
    chat_id = record.get("chat_id")
    user_id = record.get("user_id")
    if (not isinstance(token, str) or len(token) > 256 or
            _TOKEN_PATTERN.fullmatch(token) is None or
            type(chat_id) is not int or chat_id <= 0 or
            type(user_id) is not int or user_id != chat_id):
        return None
    return {"token": token, "chat_id": chat_id}


def _telegram_reachable(record: dict, request: Callable) -> bool:
    """Read bot identity and chat access; do not send a Telegram message."""
    token = record["token"]
    expected_bot_id = int(token.split(":", 1)[0])
    bot = request(token, "getMe")
    if (not isinstance(bot, dict) or bot.get("is_bot") is not True or
            type(bot.get("id")) is not int or bot["id"] != expected_bot_id):
        return False
    chat = request(token, "getChat", {"chat_id": record["chat_id"]})
    return (isinstance(chat, dict) and
            type(chat.get("id")) is int and
            chat["id"] == record["chat_id"] and
            chat.get("type") == "private")


def notifications_draft_ready(
    manifest: dict,
    stacks: Path,
    *,
    config: dict | None = None,
    ntfy_checker: Callable | None = None,
    telegram_requester: Callable | None = None,
) -> bool:
    """Check the selected existing channels with no side effects.

    A passing read-only check proves the ntfy token is currently accepted and/or
    the Telegram bot and private chat can be queried. It cannot guarantee the
    delivery of a future message or the configuration inside WUD/Uptime Kuma.
    """
    try:
        normalized = validate_manifest(manifest)
        if normalized["integrations"]["notifications"] is not True:
            return False
        root = Path(stacks)
        saved = config if config is not None else load_setup()
        if not isinstance(saved, dict):
            return False
        settings = saved.get("notifications")
        paths = saved.get("paths")
        if not isinstance(settings, dict) or not isinstance(paths, dict):
            return False
        selected = settings.get("channel")
        if not channels.known(selected):
            return False
        configured_root = paths.get("stacks_dir")
        if (not isinstance(configured_root, str) or not root.is_absolute() or
                Path(configured_root) != root or root.is_symlink() or
                not root.is_dir()):
            return False

        required_ntfy = channels.uses(selected, "ntfy")
        required_telegram = channels.uses(selected, "telegram")
        telegram = None
        if required_ntfy:
            directory = root / "ntfy"
            if directory.is_symlink() or not directory.is_dir():
                return False
            if not _ntfy_credentials(
                _read_secret(directory / ".env", MAX_NTFY_ENV_BYTES)
            ):
                return False
        if required_telegram:
            directory = root / "_lab"
            if directory.is_symlink() or not directory.is_dir():
                return False
            telegram = _telegram_credentials(
                _read_secret(directory / "telegram.json", MAX_TELEGRAM_RECORD_BYTES)
            )
            if telegram is None:
                return False

        ntfy_ok = True
        telegram_ok = True
        if required_ntfy:
            checker = ntfy_checker if ntfy_checker is not None else notifications.ntfy_token_valid
            ntfy_ok = checker(root) is True
        if required_telegram:
            request = (telegram_requester if telegram_requester is not None
                       else notifications.telegram_request)
            telegram_ok = _telegram_reachable(telegram, request) is True
        return ntfy_ok and telegram_ok
    except Exception:
        # Fail closed without leaking credentials or altering the installation.
        return False
