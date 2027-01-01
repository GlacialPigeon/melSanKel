"""Carries out what `mlsk people apply` and `remove` have to do. Nothing is asked or shown here (B49): every step says what happened as an
event, and the terminal (cli/accounts.py) or another program shows it.

Events: `ready` {person}, `failed` {person, service, reason}, `closed` {person, failed: [(service, reason)], passwords: [name],
logins: [name] of the server, notes: [text]}, `owners` {people}, `lost` {person, owner, it: a role that is gone, groups: [name] that were left,
hidden: [name] that are not shared with the person any more, passwords: [name], logins: [name] of the server}.
"""
from __future__ import annotations

import contextlib
import subprocess

import accounts
import history
import plugins
import vault_people

VAULT = accounts.VAULT
PROBLEMS = (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError)


def label(service: str) -> str:
    return plugins.get('services', service).LABEL


def reason(error) -> str:
    text = str(error).strip().splitlines()
    return text[0] if text else type(error).__name__


def note(root, event, person, services=None, **values) -> None:
    """In the history of people. An empty list of services says nothing."""
    if services != []:
        history.add(event, root=root, id=person['id'], name=person['name'], **({} if services is None else {'services': [label(service) for service in services]}), **values)


def vault_account(entry) -> list:
    """How the account of a person in Vaultwarden is found. The id first: the person can change the address."""
    made = entry.get('services', {}).get(VAULT, {})
    return [name for name in (made.get('account'), made.get('user'), entry.get('email')) if name]


class Work:
    """`addresses`: {service: address}. `admin_page(server)` opens the admin page of Vaultwarden. `doing(text)` is around everything that takes time."""

    def __init__(self, root, vault, modules, data, state, addresses, admin_page, doing=contextlib.nullcontext):
        self.root, self.vault, self.modules, self.data, self.state = root, vault, modules, data, state
        self.addresses, self.admin_page, self.doing = addresses, admin_page, doing
        self.invited, self.lost = [], {}
        vault.names = {key: rights.get('name', key) for key, rights in data['groups'].items()}

    def save(self) -> None:
        accounts.save(self.root, self.state)

    def apply(self, plan, existing):
        """The events, one after the other. What fails for one person does not stop the rest."""
        listed = {person['id']: person for person in self.data['people']}
        self._unlock(plan)
        done = set()
        for key in dict.fromkeys([*plan.missing, *plan.changes]):
            person = listed[key]
            wanted = [*plan.missing.get(key, []), *plan.changes.get(key, [])]
            failed = self._person(person, wanted, existing)
            wrong = [service for service, _ in failed]
            for event, services in (('account.made', plan.missing), ('account.changed', plan.changes)):
                note(self.root, event, person, [service for service in services.get(key, []) if service not in wrong])
            note(self.root, 'account.failed', person, wrong, ok=False)
            if len(wrong) < len(wanted):
                done.add(key)
            for service, why in failed:
                yield {'event': 'failed', 'person': person, 'service': service, 'reason': why}
            if not failed:
                yield {'event': 'ready', 'person': person}
            if key in self.lost:
                yield {'event': 'lost', 'person': person, **self.lost[key]}
        owners = [person for person in plan.new_owners if person['id'] in done]
        if owners:
            yield {'event': 'owners', 'people': owners}
        yield from self.close([{'id': key, **self.state[key]} for key in plan.leaving])

    def _unlock(self, plan) -> None:
        """Somebody comes back."""
        locked = [key for key in plan.missing if self.state.get(key, {}).get('services', {}).get(VAULT, {}).get('locked')]
        if not locked:
            return
        with self.doing('Opening the vault again'), self.admin_page(self.vault.server) as page:
            for key in locked:
                found = page.account(*vault_account(self.state[key]))
                if found:
                    page.unlock(found)
                del self.state[key]['services'][VAULT]['locked']
        self.save()

    def _person(self, person, wanted, existing) -> list:
        """Everything for one person. Returns [(service, reason)] of what did not work."""
        failed, made = [], self.state.get(person['id'], {}).get('services', {})
        for module in self.modules:
            if module.ID not in wanted:
                continue
            try:
                with self.doing(f'{person["name"]}: {module.LABEL}'):
                    there, before = made.get(module.ID, {}).get('user'), accounts.groups_before(self.state, person, module.ID)
                    if there and existing[module.ID].get(there, {}).get('active'):
                        module.Accounts().change(there, accounts.spec(person), before)
                        user = there
                    else:
                        user = accounts.make(module, person, existing,
                                             lambda service, name: self.vault.password_for(person, service.LABEL, self.addresses[service.ID], name, accounts.new_password()),
                                             before, accounts.used_names(self.state, module.ID), known=there)
                accounts.record(self.state, person, module.ID, user=user, spec=accounts.spec(person))
                self.save()
            except PROBLEMS as error:
                failed.append((module.ID, reason(error)))
        if VAULT in wanted:
            try:
                spec = accounts.vault_spec(self.data, person)
                with self.doing(f'{person["name"]}: Vaultwarden'):
                    lost = self._lost(person, spec)
                    result, member = self.vault.give(person, spec, accounts.membership(self.state.get(person['id'], {})))
                accounts.record(self.state, person, VAULT, user=person['email'], member=member, spec=spec)
                self.save()
                if result == 'invited':
                    self.invited.append(person)
                if lost:
                    self.lost[person['id']] = lost
            except PROBLEMS as error:
                failed.append((VAULT, reason(error)))
        return failed

    def _lost(self, person, spec) -> dict:
        """The shared passwords that the person could see until now and may remember (B48)."""
        entry = self.state.get(person['id'], {})
        old = entry.get('services', {}).get(VAULT, {}).get('spec') or {}
        gone = [group for group in old.get('groups', {}) if group not in spec['groups']]
        owner, it = (bool(old.get(role)) and not spec[role] for role in ('owner', 'it'))
        services = [slug for slug in old.get('manages', []) if slug not in spec.get('manages', [])]
        member = self.vault.member(*accounts.membership(entry), person['email']) if gone or owner or it or services else None
        if not member or member['status'] != vault_people.CONFIRMED:
            return {}
        names, logins = self.vault.lost(person, member, spec)
        left = [self.vault.names.get(group, group) for group in gone if group not in person['groups']]
        hidden = [self.vault.names.get(group, group) for group in gone if group in person['groups']]
        return {'owner': owner, 'it': it, 'groups': left, 'hidden': hidden, 'passwords': names, 'logins': logins} if names or logins else {}

    def close(self, leaving):
        """No access from here on, also not to the own vault. The files, the documents and the vault stay.
        The accounts in Vaultwarden come last and together: for them it starts twice."""
        done = [(person, *self._close_one(person)) for person in leaving]
        vaults = [(person, failed) for person, failed, *_ in done if VAULT in self.state[person['id']]['services'] and not any(service == VAULT for service, _ in failed)]
        if vaults:
            self._lock(vaults)
        for person, failed, known, notes in done:
            if failed:
                note(self.root, 'account.not_closed', person, [service for service, _ in failed], ok=False)
            else:
                self.state[person['id']]['closed'] = accounts.now()
                self.save()
                note(self.root, 'account.closed', person, list(self.state[person['id']]['services']))
            yield {'event': 'closed', 'person': person, 'failed': failed, 'passwords': known[0], 'logins': known[1], 'notes': notes}

    def _lock(self, vaults) -> None:
        try:
            with self.doing('Locking the personal vault'), self.admin_page(self.vault.server) as page:
                for person, failed in vaults:
                    found = page.account(*vault_account(self.state[person['id']]))
                    if found and found['email'].casefold() == self.vault.email.casefold():
                        failed.append((VAULT, 'This is the account you are signed in with'))
                        continue
                    if found:
                        page.lock(found)
                    self.state[person['id']]['services'][VAULT]['locked'] = True
        except PROBLEMS as error:
            for person, failed in vaults:
                if not self.state[person['id']]['services'][VAULT].get('locked'):
                    failed.append((VAULT, reason(error)))
        self.save()

    def _close_one(self, person) -> tuple[list, list, list]:
        """([(service, reason)] that did not work, the shared passwords that the person knew, what the others have to know)."""
        failed, known, notes, made = [], ([], []), [], self.state[person['id']]['services']
        for module in self.modules:
            user = made.get(module.ID, {}).get('user')
            if not user:
                continue
            try:
                with self.doing(f'Closing {module.LABEL}'):
                    if user in module.Accounts().existing():  # also one that is closed already: the last time something was perhaps left
                        notes += [text.format(name=person['name'].split()[0]) for text in module.Accounts().close(user) or []]
            except PROBLEMS as error:
                failed.append((module.ID, reason(error)))
        try:
            with self.doing('Closing the shared passwords'):
                member = self.vault.member(*accounts.membership(self.state[person['id']])) if VAULT in made else None
                if member:
                    if member['status'] == vault_people.CONFIRMED:
                        known = self.vault.known_passwords(person, member)
                    if member.get('userId'):
                        made[VAULT]['account'] = member['userId']
                        self.save()
                    self.vault.remove(member)
        except PROBLEMS as error:
            failed.append((VAULT, reason(error)))
        return failed, known, notes
