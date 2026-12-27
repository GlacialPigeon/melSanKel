"""Every stored format of melSanKel with its number (7.2).

A file that melSanKel writes carries the number of the format it was written in. When the program needs a newer
format, a migration (migrations.py) has to turn the old file into it; from 1.0.0 `mlsk self-update` refuses an update
for which a migration is missing. This list is the one place that says which formats exist; a test checks that no
stored format is missing from it."""
from __future__ import annotations

import importlib
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Format:
    key: str
    label: str
    module: str
    attribute: str
    file: str | None = None        # where it is stored under the data folder; None for a format that lives inside something else
    field: str = 'version'         # the JSON field that carries the number

    def current(self) -> int:
        return int(getattr(importlib.import_module(self.module), self.attribute))


FORMATS = (
    Format('config', 'Saved setup (config.toml)', 'setup_config', 'FORMAT_VERSION'),
    Format('workflow', 'Installation steps', 'phase_state', 'WORKFLOW_VERSION'),
    Format('backup-settings', 'Backup settings', 'backup_settings', 'VERSION', '_lab/backup-settings.json'),
    Format('backup-archive', 'Backup archive', 'backup_archive', 'VERSION'),
    Format('backup-inventory', 'Backup inventory', 'backup_inventory', 'SCHEMA'),
    Format('watch-settings', 'Check settings (mlsk config)', 'watch_settings', 'VERSION', '_lab/watch-settings.json'),
    Format('watch-state', 'Check state (mlsk watch)', 'watch', 'STATE_VERSION', '_lab/watch-state.json'),
    Format('telegram-bot', 'Telegram bot settings', 'telegram_bot', 'SETTINGS_VERSION', '_lab/telegram-bot.json'),
    Format('app-manifest', 'Application manifest (melsankel.yaml)', 'app_manifest', 'SCHEMA_VERSION'),
    Format('answers', 'Answers file (--answers)', 'answers', 'VERSION'),
    Format('snapshot', 'Snapshot', 'snapshot', 'VERSION'),
    Format('status', 'State of the server (mlsk status --json)', 'server_status', 'VERSION'),
    Format('history', 'History (mlsk history)', 'history', 'VERSION'),
)


def numbers() -> dict:
    """{key: number} of the formats this code writes."""
    return {item.key: item.current() for item in FORMATS}


def on_disk(root, config=None) -> dict:
    """{key: number or None} of the formats that are stored in files under `root` right now (None: no such file yet).

    Only formats with a file of their own are listed; the others live inside a backup, a manifest or a file of the user."""
    found = {'config': None if config is None else config.get('meta', {}).get('format_version')}
    for item in FORMATS:
        if not item.file:
            continue
        try:
            value = json.loads((Path(root) / item.file).read_text(encoding='utf-8')).get(item.field)
        except (OSError, ValueError, AttributeError):
            value = None
        found[item.key] = value if isinstance(value, int) else None
    return found
