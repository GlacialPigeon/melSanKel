"""The list of people (`mlsk people`): who they are, their roles and groups. Mail and the accounts in the services read it from here.

It is one file, `_lab/people.yaml`, that a person can also write by hand, for example for fifteen people at once. Nothing in it is secret.
Every person gets an `id` from melSanKel that stays the same when the name or the address changes."""
from __future__ import annotations

import os
import re
import secrets
import tempfile
from pathlib import Path

import file_owner
import history_people

FILE = '_lab/people.yaml'
ROLES = ('user', 'it', 'owner')
AREAS, LEVELS = ('files', 'documents', 'passwords'), ('none', 'view', 'edit', 'manage')  # what a group may do in the services
WAS = 'was'  # the names that a group had before, the first one first; only melSanKel writes it
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")
GROUP = re.compile(r'\w[\w -]{0,38}\w|\w')
HEADER = """\
# The people of this server. Change this list with: mlsk people edit
#
#   groups:
#     sales: {}              the usual rights: files manage, documents edit, passwords view
#     accounting: {files: edit, documents: edit, passwords: none}
#                            files: Nextcloud, documents: Paperless, passwords: Vaultwarden
#                            none, view, edit or manage (edit and share)
#   people:
#     - name: Ana Example
#       email: ana@example.com
#       roles: [user]          user, it or owner, also more of them; without this line: user
#       groups: [accounting]   only groups from the list above; this line can be left out
#
# melSanKel adds the id. Do not copy it to another person. `was` at a group are its names before: to rename a group, use mlsk people.
# Somebody with the role it can have one more line, manages, with a list like the one of the groups. It gives the logins of these services
# of the server, which can be pihole, beszel, uptime-kuma, urbackup, nginx-proxy-manager and wud.
"""


class Problems(ValueError):
    """What is wrong with the list, one sentence each."""

    def __init__(self, *found):
        super().__init__('\n'.join(found))
        self.found = found


def path(root) -> Path:
    return Path(root) / FILE


def empty() -> dict:
    return {'version': 1, 'groups': {}, 'people': []}


def new_id() -> str:
    return 'p-' + secrets.token_hex(4)


def _text(value) -> str:
    return ' '.join(value.split()) if isinstance(value, str) else ''


def _names(value):
    """A list of names; one name alone is a list too. None when it is neither."""
    value = [value] if isinstance(value, str) else [] if value is None else value
    return [_text(item) for item in value] if isinstance(value, list) and all(isinstance(item, str) for item in value) else None


def email_problem(value: str) -> str | None:
    return None if EMAIL.fullmatch(value) and len(value) <= 254 else 'enter an address such as ana@example.com.'


def group_problem(value: str) -> str | None:
    return None if GROUP.fullmatch(value) else 'use letters, numbers, spaces and hyphens, at most 40.'


def services_for_it() -> list:
    """The services that somebody with the role `it` may manage, in the order of the menu (B42)."""
    import plugins
    return sorted((module for module in plugins.load('services') if hasattr(module, 'FOR_IT')), key=lambda module: module.FOR_IT[0])


def group_key(groups: dict, name: str) -> str:
    """What a group is called inside the services: its first name. It stays the same when the group gets another one."""
    return ((groups.get(name) or {}).get(WAS) or [name])[0]


def rename_group(data: dict, old: str, new: str) -> dict:
    """The list with the new name. Raises Problems when it cannot be used."""
    groups = {}
    for name, rights in data['groups'].items():
        if name == old:
            rights, name = {**rights, WAS: list(dict.fromkeys([*rights.get(WAS, []), old]))}, new
        groups[name] = rights
    return checked({**data, 'groups': groups, 'people': [{**person, 'groups': [new if name == old else name for name in person['groups']]} for person in data['people']]})


def checked(data) -> dict:
    """The list in its full form. Raises Problems with everything that is wrong, so a person can put it right in one go."""
    if data is None:
        return empty()
    if not isinstance(data, dict):
        raise Problems('The file needs the two parts groups and people')
    found = [f'{key} is not known here' for key in data if key not in ('version', 'groups', 'people')]
    if data.get('version', 1) != 1:
        found.append('This version of the list is not known')
    groups, listed = {}, data.get('groups') or {}
    if isinstance(listed, list) and all(isinstance(item, str) for item in listed):
        listed = dict.fromkeys(listed)  # `- accounting` is just as clear
    if not isinstance(listed, dict):
        found, listed = [*found, 'groups must be a list of names'], {}
    for name, rights in listed.items():
        name, rights = _text(name if isinstance(name, str) else str(name)), rights or {}
        if group_problem(name):
            found.append(f'Group {name}: {group_problem(name)[:-1]}')
        elif name.casefold() in {other.casefold() for other in groups}:
            found.append(f'The group {name} is on the list twice')
        elif not isinstance(rights, dict) or any(area not in AREAS or level not in LEVELS for area, level in rights.items() if area != WAS):
            found.append(f'Group {name}: only {", ".join(AREAS)} with {", ".join(LEVELS)} are known')
        else:
            groups[name] = {**rights, **({WAS: _names(rights[WAS]) or []} if WAS in rights else {})}
    first = {}
    for name in groups:
        key = group_key(groups, name).casefold()
        if key in first:
            renamed = name if groups[name].get(WAS) else first[key]
            found.append(f'The group {renamed} had the name {group_key(groups, renamed)} before. Choose another name for the other group')
        first[key] = name
    people, seen, identifiers = [], set(), set()
    entries = data.get('people') or []
    if not isinstance(entries, list):
        found, entries = [*found, 'people must be a list'], []
    for number, entry in enumerate(entries, 1):
        entry = entry if isinstance(entry, dict) else {}
        name, email = _text(entry.get('name')), _text(entry.get('email'))
        who = name or email or f'Person {number}'
        if not name or len(name) > 80:
            found.append(f'{who}: the name is missing or too long')
        if email_problem(email):
            found.append(f'{who}: the email address is missing or not correct')
        again = bool(email) and email.casefold() in seen
        if again:
            found.append(f'{email} is on the list already')
        seen.add(email.casefold())
        roles, chosen = _names(entry.get('roles')), _names(entry.get('groups'))
        for role in roles or []:
            if role not in ROLES:
                found.append(f'{who}: the role {role} is not known, use {", ".join(ROLES)}')
        for group in chosen or []:
            if group not in groups:
                found.append(f'{who}: the group {group} is not in the list of groups')
        if roles is None or chosen is None:
            found.append(f'{who}: write roles and groups as [one, two]')
        manages = _names(entry.get('manages'))
        if manages:
            known = {name.casefold(): module.ID for module in services_for_it() for name in (module.ID, module.LABEL)}
            found += [f'{who}: the service {name} is not known, use {", ".join(dict.fromkeys(known.values()))}' for name in manages if name.casefold() not in known]
            if 'it' not in (roles or []):
                found.append(f'{who}: only somebody with the role it can manage services')
            manages = [slug for slug in dict.fromkeys(known.values()) if slug in {known.get(name.casefold()) for name in manages}]
        elif manages is None:
            found.append(f'{who}: write manages as [one, two]')
        found += [f'{who}: {key} is not known here' for key in entry if key not in ('id', 'name', 'email', 'roles', 'groups', 'manages')]
        identifier = entry.get('id') or new_id()
        if identifier in identifiers and not again:  # the same person twice is said once
            found.append(f'{who}: this id belongs to somebody else, delete the line')
        identifiers.add(identifier)
        people.append({'id': identifier, 'name': name, 'email': email, 'roles': [role for role in ROLES if role in (roles or ['user'])], 'groups': sorted(set(chosen or [])),
                       **({'manages': manages} if manages else {})})
    if people and not any('owner' in person['roles'] for person in people):
        found.append('The list needs an owner')
    if found:
        raise Problems(*found)
    return {'version': 1, 'groups': groups, 'people': people}


def _together(text: str):
    """The data of the file. YAML keeps only the last of two parts with the same name, so somebody who puts a whole list below
    the old one would lose the people above without a word: here such parts are put together, and any other double line is named."""
    import yaml
    loader, found = yaml.SafeLoader(text), []
    try:
        root = loader.get_single_node()
        if not isinstance(root, yaml.MappingNode):
            return loader.construct_document(root) if root is not None else None

        def join(node, into):
            """The entries of a mapping, the same key only once; `into(key, first, second)` says what two values become."""
            kept = {}
            for key, value in node.value:
                name = getattr(key, 'value', None) if isinstance(key, yaml.ScalarNode) else id(key)
                kept[name] = (key, value if name not in kept else into(key, kept[name][1], value))
            node.value = list(kept.values())
            return node

        def twice(key, first, second):
            if getattr(first, 'value', None) != getattr(second, 'value', None):
                found.append(f'Line {key.start_mark.line + 1}: {key.value} is there twice')
            return first

        def rights(key, first, second):
            both = [node for node in (first, second) if isinstance(node, yaml.MappingNode)]
            if len(both) < 2:
                return both[0] if both else first
            first.value = first.value + second.value
            return first

        def part(key, first, second):
            if type(first) is type(second) and isinstance(first, yaml.CollectionNode):
                first.value = first.value + second.value
                return first
            empty = [node for node in (first, second) if not node.value or getattr(node, 'tag', '').endswith(':null')]
            return (second if empty[0] is first else first) if empty else twice(key, first, second)

        join(root, part)
        for key, value in root.value:
            if key.value == 'groups' and isinstance(value, yaml.MappingNode):
                for _, group in join(value, rights).value:
                    if isinstance(group, yaml.MappingNode):
                        join(group, twice)
            if key.value == 'people' and isinstance(value, yaml.SequenceNode):
                for person in value.value:
                    if isinstance(person, yaml.MappingNode):
                        join(person, twice)
        if found:
            raise Problems(*found)
        return loader.construct_document(root)
    finally:
        loader.dispose()


def parse(text: str) -> dict:
    import yaml  # installed in step 2, the commands are loaded before it
    try:
        return checked(_together(text))
    except yaml.YAMLError as error:
        tab = next((number for number, line in enumerate(text.splitlines(), 1) if '\t' in line[:len(line) - len(line.lstrip())]), None)
        if tab:
            raise Problems(f'Line {tab} starts with a tab. Use spaces') from None
        mark = getattr(error, 'problem_mark', None)
        raise Problems(f'Line {mark.line + 1} is not written correctly. Compare it with the example at the top' if mark else 'The file cannot be read') from None


def dump(data: dict) -> str:
    import yaml

    class Dumper(yaml.SafeDumper):
        def increase_indent(self, flow=False, indentless=False):  # two spaces before `- name`, as in the example at the top
            return super().increase_indent(flow, False)
    return HEADER + '\n' + yaml.dump(data, Dumper=Dumper, sort_keys=False, allow_unicode=True, default_flow_style=None, width=1000)


def load(root) -> dict:
    file = path(root)
    return parse(file.read_text(encoding='utf-8')) if file.exists() else empty()


def save(root, data: dict) -> dict:
    data, file = checked(data), path(root)
    try:
        before = load(root)
    except (Problems, OSError):  # it was damaged by hand, so nobody can say what changes now
        before = None
    fd, temporary = tempfile.mkstemp(prefix='.people-', dir=file.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(dump(data))
        os.chmod(temporary, 0o600)
        file_owner.as_folder(temporary, file)
        os.replace(temporary, file)
    finally:
        Path(temporary).unlink(missing_ok=True)
    if before is not None:
        history_people.record(root, before, data)
    return data
