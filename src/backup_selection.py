"""What of a user application goes into the full backup: all of it, all but some folders, or nothing.

The rules live here and nowhere else. The manifest asks `validate_exclude` when it is saved, the inventory asks
`selection` when the backup is planned, and the restore asks `missing_paths` to tell the person what is not in a
backup. This module reads no files and runs nothing.

A user application chooses with two settings:
    integrations.backup  true or false       (false: the application is not in the backup at all)
    backup.exclude       [paths]             (relative to the application folder, no `..`, no wildcards)
"""
from __future__ import annotations

from pathlib import PurePosixPath

import compose_files

MAX_EXCLUDES = 64
# The files that make the project start again: they are never left out of a backup.
PROTECTED = frozenset({'compose.yaml', 'manifest.json', 'dependencies.json', '.env', '.melsankel-state.json',
                       'compose.melsankel.yaml', *compose_files.SOURCE_OVERRIDES})
WILDCARDS = frozenset('*?[]{}')


class SelectionError(ValueError):
    """A backup setting cannot be used."""


def _one(value, index):
    if not isinstance(value, str) or not value.strip():
        raise SelectionError(f'backup.exclude[{index}] must be a path as text.')
    if value != value.strip() or '\\' in value or '\0' in value:
        raise SelectionError(f'backup.exclude: "{value}" is not a plain path.')
    if any(char in WILDCARDS for char in value):
        raise SelectionError(f'backup.exclude: "{value}" has a wildcard. Write the exact folder.')
    path = PurePosixPath(value)
    if path.is_absolute() or value.startswith('~'):
        raise SelectionError(f'backup.exclude: "{value}" must be relative to the application folder.')
    if '..' in path.parts:
        raise SelectionError(f'backup.exclude: "{value}" must stay inside the application folder.')
    clean = path.as_posix()
    if clean in ('.', ''):
        raise SelectionError('backup.exclude: the whole folder cannot be a path here. Choose "nothing" instead.')
    if clean in PROTECTED:
        raise SelectionError(f'backup.exclude: "{clean}" is needed to start the application again, it cannot be left out.')
    return clean


def validate_exclude(paths) -> list[str]:
    """The paths in one normal form, without repeats and without a path inside another one. Raises SelectionError."""
    if paths is None:
        return []
    if not isinstance(paths, list):
        raise SelectionError('backup.exclude must be a list of paths.')
    if len(paths) > MAX_EXCLUDES:
        raise SelectionError(f'backup.exclude holds at most {MAX_EXCLUDES} paths.')
    clean = sorted({_one(value, index) for index, value in enumerate(paths)})
    return [item for item in clean
            if not any(item.startswith(other + '/') for other in clean if other != item)]


def validate_section(section) -> dict:
    """The `backup` section of a manifest: only `exclude` is known."""
    if not isinstance(section, dict):
        raise SelectionError('backup must be a mapping with exclude: [paths].')
    unknown = sorted(set(section) - {'exclude'})
    if unknown:
        raise SelectionError('backup: unknown keys: ' + ', '.join(unknown) + '.')
    return {'exclude': validate_exclude(section.get('exclude'))}


def included(entry: dict) -> bool:
    """False only when a user application was told to stay out of the backup. Core services are always in."""
    import app_registry
    if not app_registry.is_user_app(entry):
        return True
    return (entry.get('integrations') or {}).get('backup', True) is not False


def excluded_paths(entry: dict) -> list[str]:
    """The folders of the application that are left out, as the registry entry holds them."""
    import app_registry
    if not app_registry.is_user_app(entry):
        return []
    try:
        return validate_exclude(entry.get('backup_exclude'))
    except SelectionError:
        raise SelectionError('The backup setting of ' + str(entry.get('slug')) + ' is not valid.') from None


def selection(apps: list) -> list[tuple[dict, list[str]]]:
    """(application, left-out paths) for every application that is part of the backup, in the order given."""
    return [(entry, excluded_paths(entry)) for entry in apps if included(entry)]


def mode(entry: dict) -> str:
    """`everything`, `partial` or `nothing`: how the wizard and the listings name the choice."""
    if not included(entry):
        return 'nothing'
    return 'partial' if excluded_paths(entry) else 'everything'


def missing_paths(inventory_root: dict) -> list[str]:
    """The paths that a backup root left out on purpose (empty for core services and complete applications)."""
    return list(inventory_root.get('exclude') or [])
