"""The accounts of the people on the list (`mlsk people apply`): what is missing, what changes and who leaves.

A service with accounts has a class `Accounts` in its file (dev/plugins.md). Vaultwarden is different, because only a person can open it with
a master password (vault_people.py). What melSanKel has made is in `_lab/accounts.json`, by the `id` of the person; there is no password in it.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import time
import unicodedata
from pathlib import Path

import file_owner
import people
import plugins

FILE = '_lab/accounts.json'
VAULT = 'vaultwarden'
AREA = {'nextcloud': 'files', 'paperless': 'documents', VAULT: 'passwords'}
RULES = 2  # higher when a role means something else in a service, so the accounts that are there already follow. 2: `it` administers nothing (B38)
DEFAULT_LEVEL = {'files': 'manage', 'documents': 'edit', 'passwords': 'view'}


def load(root) -> dict:
    """{id: {'name', 'email', 'services': {service: {'user', 'spec', 'groups', 'since'}}}}. `closed` and `deleted` say when that happened. An entry
    never goes away, because a backup from before that has the account; what it had is then in `gone`."""
    path = Path(root) / FILE
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def save(root, state: dict) -> None:
    path = Path(root) / FILE
    fd, temporary = tempfile.mkstemp(prefix='.accounts-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(json.dumps(state, indent=2, ensure_ascii=False) + '\n')
        os.chmod(temporary, 0o600)
        file_owner.as_folder(temporary, path)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def now() -> str:
    """In the form of the names of the backups, so the two can be compared."""
    return time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())


def with_accounts(installed) -> list:
    """The services with accounts of their own that are on this server."""
    found = [module for module in plugins.load('services') if hasattr(module, 'Accounts') and module.ID in installed]
    return sorted(found, key=lambda module: getattr(module, 'EXTRA_ORDER', module.ORDER))


def level(data: dict, group: str, area: str) -> str:
    return data['groups'].get(group, {}).get(area, DEFAULT_LEVEL[area])


def keyed(data: dict) -> dict:
    """The list with the groups under the name they have inside the services, so another name changes no account. `name` is the one of today."""
    groups = data['groups']
    return {**data, 'groups': {people.group_key(groups, name): {**rights, 'name': name} for name, rights in groups.items()},
            'people': [{**person, 'groups': sorted(people.group_key(groups, name) for name in person['groups']), 'group_names': person['groups']} for person in data['people']]}


def known_again(data, state) -> bool:
    """Somebody who left and is on the list again is the same person, also when the entry in the list is a new one. True when the list changed."""
    left = {entry['email'].casefold(): identifier for identifier, entry in state.items() if entry.get('closed') and not entry.get('deleted')}
    listed, changed = {person['id'] for person in data['people']}, False
    for person in data['people']:
        old = left.get(person['email'].casefold())
        if person['id'] not in state and old and old not in listed:
            person['id'], changed = old, True
    return changed


def user_name(name: str, email: str, taken) -> str:
    """`Žiga Čuček` is `ziga.cucek`. With somebody of that name already there: `ziga.cucek2`."""
    plain = unicodedata.normalize('NFKD', name.translate(str.maketrans('đĐłŁøØß', 'dDlLoOs'))).encode('ascii', 'ignore').decode().lower()
    first = '.'.join(re.findall(r'[a-z0-9]+', plain)) or re.sub(r'[^a-z0-9.]', '', email.split('@')[0].lower()) or 'person'
    first, number = first[:50], 1
    while (first if number == 1 else f'{first}{number}') in taken:
        number += 1
    return first if number == 1 else f'{first}{number}'


def new_password() -> str:
    return secrets.token_urlsafe(18)


def spec(person: dict) -> dict:
    """What an account is made from. When it is not the same as the last time, the account changes."""
    return {'name': person['name'], 'email': person['email'], 'roles': person['roles'], 'groups': person['groups'], 'rules': RULES}


def vault_spec(data: dict, person: dict) -> dict:
    rights = {group: level(data, group, 'passwords') for group in person['groups']}
    manages = {'manages': person['manages']} if person.get('manages') and 'owner' not in person['roles'] else {}  # an owner has them all
    return {**manages, 'email': person['email'], 'owner': 'owner' in person['roles'], 'it': 'it' in person['roles'], 'groups': {group: right for group, right in rights.items() if right != 'none'}}


def was_owner(entry: dict) -> bool:
    """Whether somebody has an account that was made for an owner."""
    made = entry.get('services', {}).values()
    return not entry.get('closed') and any(item['spec'].get('owner') or 'owner' in item['spec'].get('roles', []) for item in made)


class Plan:
    """`missing`, `changes`: {id: [service]}; `leaving`: ids of people who are not on the list any more and still have access;
    `new_owners`: the people who become an owner with it, `owners`: those who are one already."""

    def __init__(self, data, state, modules, existing, vault=True):
        self.missing, self.changes, self.leaving = {}, {}, []
        listed = {person['id'] for person in data['people']}
        for person in data['people']:
            made = state.get(person['id'], {}).get('services', {})
            closed = state.get(person['id'], {}).get('closed')
            for module in modules:
                record = made.get(module.ID)
                if closed or not record or not existing[module.ID].get(record['user'], {}).get('active'):
                    self.missing.setdefault(person['id'], []).append(module.ID)
                elif record['spec'] != spec(person):
                    self.changes.setdefault(person['id'], []).append(module.ID)
            if vault:
                record = made.get(VAULT)
                if closed or not record:
                    self.missing.setdefault(person['id'], []).insert(0, VAULT)
                elif record['spec'] != vault_spec(data, person):
                    self.changes.setdefault(person['id'], []).insert(0, VAULT)
        self.leaving = [identifier for identifier, record in state.items() if identifier not in listed and not record.get('closed') and record.get('services')]
        self.names = {**{identifier: record['name'] for identifier, record in state.items() if record.get('name')}, **{person['id']: person['name'] for person in data['people']}}
        owners = [person for person in data['people'] if 'owner' in person['roles']]
        self.owners = [person for person in owners if was_owner(state.get(person['id'], {}))]
        self.new_owners = [person for person in owners if person not in self.owners]

    def as_data(self) -> dict:
        """The same for another program, without anything secret."""
        def services(part):
            return [{'id': key, 'name': self.names[key], 'services': list(value)} for key, value in part.items()]

        def who(listed):
            return [{'id': person['id'], 'name': person['name'], 'email': person['email']} for person in listed]
        return {'version': 1, 'missing': services(self.missing), 'changes': services(self.changes), 'leaving': [{'id': key, 'name': self.names[key]} for key in self.leaving],
                'owners': who(self.owners), 'new_owners': who(self.new_owners)}

    def __bool__(self):
        return bool(self.missing or self.changes or self.leaving)


def waiting(data, state, installed) -> bool:
    """Whether `mlsk people apply` has something to do, as far as it is known without asking the services."""
    modules = with_accounts(installed)
    known = {module.ID: {entry['services'][module.ID]['user']: {'active': True} for entry in state.values() if module.ID in entry['services']} for module in modules}
    return bool(Plan(keyed(data), state, modules, known))


def record(state, person, service, **values) -> None:
    entry = state.setdefault(person['id'], {'services': {}})
    before = entry['services'].get(service, {})
    entry.update({'name': person['name'], 'email': person['email']})
    for state_of in ('closed', 'deleted', 'gone'):
        entry.pop(state_of, None)
    entry['services'][service] = {**values, 'groups': sorted({*before.get('groups', []), *person['groups'], *person.get('group_names', [])}), 'made': before.get('made') or now(), 'since': now()}


def forget(state, identifier, service) -> None:
    """The account is deleted in the service."""
    entry = state[identifier]
    entry.setdefault('gone', {})[service] = entry['services'].pop(service)


def _again(entry, made, service=None) -> dict:
    """The accounts that somebody had at `made`, the time of a backup, and does not have any more."""
    if entry.get('closed', '') <= made:
        return {}
    return {name: item for name, item in {**entry.get('gone', {}), **entry['services']}.items() if item['made'] <= made and service in (None, name)}


def lost_after(root, made, service=None) -> dict:
    """{id: name} of the people whose access comes back with a backup from `made`; with `service` only that one is restored."""
    return {identifier: entry['name'] for identifier, entry in load(root).items() if _again(entry, made, service)}


def restored(root, made, service) -> bool:
    """One service is as it was at `made`, the list is not. Whoever lost access since then has it again, and what changed since then has to be
    done once more. True when something is left for `mlsk people apply`."""
    state, changed = load(root), False
    active = {entry['services'][service]['user'] for entry in state.values() if service in entry['services'] and not entry.get('closed')}
    for entry in state.values():
        old = _again(entry, made, service).get(service)
        if old:
            if old['user'] in active:
                continue
            entry['services'] = {**({} if entry.get('deleted') else entry['services']), service: old}
            entry.get('gone', {}).pop(service, None)
            entry.pop('closed')
            entry.pop('deleted', None)
            changed = True
        elif not entry.get('closed') and entry['services'].get(service, {}).get('since', '') > made:
            entry['services'][service]['spec'] = {}
            changed = True
    if changed:
        save(root, state)
    return changed


def groups_before(state, person, service) -> list:
    """Every group that melSanKel ever put an account in. One that is gone from the list is only known from here."""
    return state.get(person['id'], {}).get('services', {}).get(service, {}).get('groups', [])


def used_names(state, service) -> set:
    """Also those of deleted accounts: with an old backup the account is back, and nobody else may be signed in to it."""
    return {record['user'] for entry in state.values() for part in ('services', 'gone') for name, record in entry.get(part, {}).items() if name == service}


def membership(entry) -> list:
    """How the membership of a person in Vaultwarden is found."""
    made = entry.get('services', {}).get(VAULT, {})
    return [name for name in (made.get('member'), made.get('user')) if name]


def make(module, person, existing, password_for, before=(), used=(), known=None) -> str:
    """The account in one service. Returns its user name. `known`: the one that the person had. That one, or one with the address of the
    person, is taken over instead of a second one, which would leave the files behind in the first."""
    accounts, found = module.Accounts(), existing[module.ID]
    own = known if known in found and not found[known].get('system') else next((name for name, item in found.items() if (item.get('email') or '').casefold() == person['email'].casefold() and not item.get('system')), None)
    if own and found[own]['active']:
        accounts.change(own, spec(person), before)
        return own
    user = own or user_name(person['name'], person['email'], {*found, *used})
    password = password_for(module, user)
    if own:
        accounts.open(own, password)
    else:
        accounts.create(user, spec(person), password)
        found[user] = {'active': True, 'email': person['email']}
    accounts.change(user, spec(person), before)
    return user
