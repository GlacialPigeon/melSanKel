"""Which things are stopped together for a backup (D21): the core first, then one group per user application.

The core services are copied together. Every user application is its own group, stopped, copied and started
before the next one, so a big application only stops itself. Applications that share data are one group: a folder
that two projects use is only consistent while both are stopped. An application that shares data with the core
joins the core group. Control files and the saved settings always belong to the core.

This module only reads the plan of the inventory. It stops nothing and reads no files.
"""
from __future__ import annotations

CORE = 'core'


def _users(root: dict) -> set[str]:
    """The applications that need this root: its own, those that mount it, those that refer to it."""
    found = set(root.get('users') or [])
    if root.get('app'):
        found.add(root['app'])
    for binding in root.get('bindings') or []:
        if isinstance(binding, dict) and binding.get('app'):
            found.add(binding['app'])
    return found


def plan_groups(inventory: dict, user_apps) -> list[dict]:
    """[{name, core, slugs, roots}] in the order they are backed up. `user_apps` are the slugs that stop on their own, not with the core.

    A group of one user application is named `app:SLUG`; several that share data `app:A+B`.
    """
    user_apps = set(user_apps)
    slugs = list(inventory.get('apps', []))
    parent: dict[str, str] = {CORE: CORE}

    def find(node):
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def join(nodes):
        nodes = [find(node) for node in nodes]
        for node in nodes[1:]:
            parent[find(node)] = nodes[0]

    def node_of(slug):
        return slug if slug in user_apps else CORE

    for slug in slugs:
        find(node_of(slug))
    for root in inventory.get('roots', []):
        owners = {node_of(slug) for slug in _users(root)}
        if root.get('kind') in ('control', 'config') or not owners:
            owners.add(CORE)
        join(sorted(owners))
    groups: dict[str, dict] = {}
    for slug in slugs:
        groups.setdefault(find(node_of(slug)), {'slugs': [], 'roots': []})['slugs'].append(slug)
    for root in inventory.get('roots', []):
        owners = [node_of(slug) for slug in sorted(_users(root))]
        key = find(owners[0]) if owners and root.get('kind') not in ('control', 'config') else find(CORE)
        groups.setdefault(key, {'slugs': [], 'roots': []})['roots'].append(root['archive'])
    core_key = find(CORE)
    groups.setdefault(core_key, {'slugs': [], 'roots': []})
    ordered = [(core_key, groups.pop(core_key))]
    ordered += sorted(groups.items(), key=lambda item: sorted(item[1]['slugs']))
    result = []
    for key, value in ordered:
        is_core = key == core_key
        names = sorted(slug for slug in value['slugs'] if slug in user_apps)
        result.append({'name': CORE if is_core else 'app:' + '+'.join(names), 'core': is_core,
                       'slugs': list(value['slugs']), 'roots': value['roots']})
    return result


def parts(groups: list[dict]) -> list[dict]:
    """The `parts` of the archive header: one per group."""
    return [{'name': group['name'], 'roots': list(group['roots'])} for group in groups]
