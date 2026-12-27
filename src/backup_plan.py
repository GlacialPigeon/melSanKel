"""What a full backup holds and in which groups. An application that cannot be copied is left out, with the reason: its Compose file is broken,
its disk is not connected. The others do not wait for it.

Only what stops on its own can be left out: the applications of the person and the extras. A core service that cannot be copied stops the
backup before anything else happens."""
from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import NamedTuple

import app_registry
import backup_groups
import backup_inventory
import backup_manager as manager
import backup_selection
import extras


class Plan(NamedTuple):
    inventory: dict
    groups: list    # backup_groups.plan_groups, each with its size in bytes
    left: dict      # {service: why it is not in the backup}


def optional(apps) -> set[str]:
    """An extra service stops on its own like an application, so the core is not away for it."""
    ids = {module.ID for module in extras.modules()}
    return {entry['slug'] for entry in apps if app_registry.is_user_app(entry) or entry['slug'] in ids}


def _size(inventory: dict, group: dict, place) -> int:
    """The bytes of regular files. Reads no content, only sizes."""
    total = 0
    for _, path in backup_inventory.entries(inventory, place, only=set(group['roots'])):
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            total += info.st_size
    return total


def _without_folder(apps, root) -> dict[str, str]:
    """An application that ran here and whose folder is gone, for example after a restore from a backup that did not have it."""
    here = {entry['slug'] for entry in app_registry.with_project(apps, root)}
    return {entry['slug']: 'its folder is missing' for entry in apps
            if entry['slug'] not in here and entry.get('deployment') == 'deployed' and backup_selection.included(entry)}


def make(root, place, *, only=None, inspect=True) -> Plan:
    """`place`: the folder where the archive is made. `only`: one service alone; nothing is left out then."""
    root = Path(root)
    apps = json.loads((root / '_lab/apps.json').read_text())
    alone = optional(apps)
    left = {} if only else _without_folder(apps, root)
    while True:
        try:
            inventory = manager.plan_inventory(root, inspect=inspect, only=only, place=place, left=left)
        except backup_inventory.AppProblem as problem:
            if only or problem.slug not in alone or problem.slug in left:
                raise
            left[problem.slug] = problem.reason
            continue
        groups = backup_groups.plan_groups(inventory, alone if inventory.get('apps') else set())
        for group in groups:
            try:
                group['size'] = _size(inventory, group, place)
            except manager.FAILS as error:
                if only or group['core']:
                    raise
                left.update(dict.fromkeys(group['slugs'], backup_inventory.reason(error)))
                break
        else:
            return Plan(inventory, groups, left)
