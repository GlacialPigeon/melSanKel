"""The accounts of the people on the list: created, changed, confirmed, closed and given away. With real containers: dev/experiments/p15_accounts.sh."""
import base64
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import accounts
import cli.accounts as command
import cli.base as base
import cli.people as people_command
import history
import people
import plugins
import vault_people
import vault_sync
import watch

ANA = {'id': 'p-1', 'name': 'Ana Example', 'email': 'ana@example.com', 'roles': ['owner'], 'groups': ['accounting']}
BOR = {'id': 'p-2', 'name': 'Bor Žagar', 'email': 'bor@example.com', 'roles': ['user', 'it'], 'groups': []}
BOTH = {'groups': {'accounting': {'files': 'view', 'passwords': 'edit'}}, 'people': [ANA, BOR]}


class Service:
    """A service with accounts, in memory."""
    def __init__(self, name, label):
        self.ID, self.LABEL, self.users, self.log, self.broken = name, label, {'admin': {'active': True, 'email': 'ana@example.com', 'system': True}}, [], ''

    def Accounts(self):
        return self

    def _step(self, *what):
        if self.broken == what[0]:
            raise RuntimeError('it is full')
        self.log.append(what)

    def existing(self):
        return {name: dict(item) for name, item in self.users.items()}

    def prepare(self):
        self._step('prepare')

    def create(self, user, spec, password):
        self._step('create', user, password)
        self.users[user] = {'active': True, 'email': spec['email']}

    def open(self, user, password):
        self._step('open', user, password)
        self.users[user]['active'] = True

    def change(self, user, spec, before=()):
        self._step('change', user, spec['roles'], spec['groups'], list(before))

    def close(self, user):
        self._step('close', user)
        self.users[user]['active'] = False
        return ["{name}'s link for people outside is deleted."] if self.ID == 'nextcloud' else None

    def delete(self, user, to=None):
        self._step('delete', user, to)
        del self.users[user]


class Vault:
    """The organization, in memory."""
    def __init__(self):
        self.email, self.server, self.people, self.entries, self.found, self.log = 'ana@example.com', 'https://vault.example.com', {}, {}, [{'id': 'o', 'name': 'Company'}], []

    def organizations(self):
        return self.found

    def keep_server_logins(self):
        return 0

    def use(self, organization):
        self.log.append(('use', organization['id']))

    def password_for(self, person, name, address, user, new):
        return self.entries.setdefault((person['id'], name, user), new)

    def give(self, person, spec, known=()):
        found = self.member(*known, person['email'])
        new = not found
        if new:
            found = self.people[person['email']] = {'id': 'm-' + person['id'], 'userId': 'u-' + person['id'], 'email': person['email'], 'status': 0}
        found['spec'] = spec
        return 'invited' if new else 'member', found['id']

    def members(self):
        return list(self.people.values())

    def member(self, *who):
        return next((item for name in who for item in self.people.values() if name in (item['id'], item['email'])), None)

    def confirm(self, member):
        member['status'] = 2

    def invite_again(self, member):
        self.log.append(('again', member['email']))

    def known_passwords(self, person, member):
        return ['Bank', 'Supplier portal'], ['Pi-hole']

    def lost(self, person, member, spec):
        return ['Bank'], []

    def rename_group(self, key, name):
        self.log.append(('rename', key, name))

    def remove(self, member):
        self.people = {key: item for key, item in self.people.items() if item['id'] != member['id']}

    def forget(self, person):
        self.log.append(('forget', person['id']))


class Page:
    """The admin page: the accounts, in memory."""
    def __init__(self):
        self.log, self.broken, self.accounts = [], False, {'u-p-1': 'ana@example.com', 'u-p-2': 'bor@example.com'}

    @contextlib.contextmanager
    def opened(self, server):
        self.log.append('on')
        try:
            yield self
        finally:
            self.log.append('off')

    def account(self, *who):
        return next(({'id': key, 'email': email} for name in who for key, email in self.accounts.items() if name in (key, email)), None)

    def lock(self, account):
        if self.broken:
            raise RuntimeError('no answer')
        self.log.append('lock ' + account['id'])

    def unlock(self, account):
        self.log.append('unlock ' + account['id'])

    def delete(self, account):
        self.log.append('delete ' + account['id'])
        del self.accounts[account['id']]


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / '_lab').mkdir()
        (self.root / '_lab/apps.json').write_text(json.dumps([{'slug': name, 'name': name, 'url': f'https://{name}.example.com'} for name in ('nextcloud', 'paperless', 'vaultwarden', 'mailpit')]))
        self.cloud, self.documents, self.vault = Service('nextcloud', 'Nextcloud'), Service('paperless', 'Paperless'), Vault()
        self.page, self.told = Page(), []
        people.save(self.root, BOTH)

        @contextlib.contextmanager
        def opened(*reason):
            yield {}, 'https://vault.example.com'
        for item in (patch.object(base, 'ROOT', self.root), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'}),
                     patch.object(accounts, 'with_accounts', lambda installed: [self.cloud, self.documents]), patch.object(command.services, 'is_running', lambda slug: True),
                     patch.object(vault_sync, 'opened', opened), patch.object(vault_people, 'Vault', lambda env, server: self.vault), patch.object(command.os, 'geteuid', lambda: 1000),
                     patch.object(people_command, '_refresh_mail', lambda: None), patch.object(people_command, '_refresh_services', lambda: None),
                     patch.object(command.notifications, 'notify', lambda *what, **_: self.told.append(what)), patch.object(command.platform, 'node', lambda: 'office'),
                     patch.object(command.setup_config, 'load', lambda: {'access': {'outside': 'tailscale'}}),
                     patch.object(command.vault_commands, 'admin_page', self.page.opened), patch.object(command.mail_relay, 'saved', lambda root: {'sender': 'office@example.com'})):
            item.start()
            self.addCleanup(item.stop)

    def run_it(self, action, *typed, name=None, stops=False):
        screen, typed = io.StringIO(), [*typed]
        if action == 'apply' and typed and typed[0] != 'owner':
            state = accounts.load(self.root)  # a new owner is asked about first
            typed = [*(['1'] if any('owner' in person['roles'] and not accounts.was_owner(state.get(person['id'], {})) for person in people.load(self.root)['people']) else []), *typed]
        typed = [item for item in typed if item != 'owner']

        def answer(_prompt=''):
            if not typed:
                raise EOFError
            return typed.pop(0)
        with patch('builtins.input', answer), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            if stops:
                with self.assertRaises(SystemExit):
                    command.run(action, name)
            else:
                command.run(action, name)
        self.assertEqual(typed, [])
        self.assertTrue(all(len(line) <= 80 for line in screen.getvalue().splitlines()), screen.getvalue())
        return screen.getvalue()

    def save(self, *listed, groups=None):
        people.save(self.root, {'groups': BOTH['groups'] if groups is None else groups, 'people': [*listed]})


class Create(Case):
    def test_everything_for_everybody_and_nothing_the_second_time(self):
        text = self.run_it('apply', '1')
        self.assertIn('  These accounts are missing:\n\n  Ana Example  Vaultwarden, Nextcloud, Paperless\n  Bor Žagar    Vaultwarden, Nextcloud, Paperless\n\n  [1] Create them\n  [2] Cancel\n', text)
        self.assertIn('  ✓ The accounts of Ana Example are ready (1 of 2)\n  ✓ The accounts of Bor Žagar are ready (2 of 2)\n', text)
        self.assertNotIn('This can take', text)
        self.assertIn('Then confirm them with: mlsk people confirm', text)
        self.assertEqual(set(self.cloud.users), {'admin', 'ana.example', 'bor.zagar'}, 'the administrator with the same address is not taken over')
        self.assertEqual(self.vault.people['ana@example.com']['spec'], {'email': 'ana@example.com', 'owner': True, 'it': False, 'groups': {'accounting': 'edit'}})
        password = self.vault.entries['p-1', 'Nextcloud', 'ana.example']
        self.assertIn(('create', 'ana.example', password), self.cloud.log)
        self.assertNotEqual(password, self.vault.entries['p-1', 'Paperless', 'ana.example'])
        file = self.root / accounts.FILE
        self.assertNotIn(password, file.read_text() + text)
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertIn('✓ Everybody on the list has their accounts', self.run_it('apply'))

    def test_many_people_are_shown_as_numbers(self):
        self.save(ANA, *({'id': f'p-x{n}', 'name': f'Person {n}', 'email': f'p{n}@example.com', 'groups': []} for n in range(11)))
        text = self.run_it('apply', '2', '3')
        first, everybody = text.split('[2] Show everybody', 1)
        self.assertIn('  Vaultwarden  12 people\n  Nextcloud    12 people\n', first)
        self.assertNotIn('Person 7', first)
        self.assertIn('Person 7', everybody)
        self.assertIn('Nothing was changed.', everybody)
        self.assertEqual(self.cloud.log, [])

    def test_cancel_changes_nothing(self):
        self.assertIn('Nothing was changed.', self.run_it('apply', '2'))
        self.assertEqual((self.cloud.log, self.documents.log, self.vault.people), ([], [], {}))

    def test_one_that_fails_does_not_stop_the_others_and_keeps_its_password(self):
        self.documents.broken = 'change'
        text = self.run_it('apply', '1', stops=True)
        self.assertIn('  ✗ Ana Example, Paperless: it is full\n', text)
        self.assertIn('Try it again with: mlsk people apply', text)
        password = self.vault.entries['p-1', 'Paperless', 'ana.example']
        self.documents.broken = ''
        text = self.run_it('apply', '1')
        self.assertIn('  Ana Example  Paperless\n', text)
        self.assertEqual(set(self.documents.users), {'admin', 'ana.example', 'bor.zagar'}, 'no second account')
        self.assertEqual(self.vault.entries['p-1', 'Paperless', 'ana.example'], password)

    def test_a_group_that_is_gone_takes_its_access_with_it(self):
        self.run_it('apply', '1')
        self.save({**ANA, 'groups': []}, BOR, groups={})
        text = self.run_it('apply', '1')
        self.assertIn('  These accounts change:\n\n  Ana Example  Vaultwarden, Nextcloud, Paperless\n\n  [1] Do it\n', text)
        self.assertEqual(self.cloud.log[-1], ('change', 'ana.example', ['owner'], [], ['accounting']))
        self.assertEqual(self.vault.people['ana@example.com']['spec']['groups'], {})

    def test_who_was_taken_off_the_list_by_hand_loses_access(self):
        self.run_it('apply', '1')
        self.save(ANA)
        text = self.run_it('apply', '1')
        self.assertIn('  These people are not on the list any more and lose access:\n\n  Bor Žagar  ', text)
        self.assertIn('✓ Bor Žagar has no access any more', text)
        self.assertFalse(self.cloud.users['bor.zagar']['active'])

    def test_the_organization_and_mail_that_is_off(self):
        self.vault.found = []

        def later():
            self.vault.found = [] if self.vault.found is None else self.vault.found
            found, self.vault.found = self.vault.found, [{'id': 'o', 'name': 'Company'}]
            return found
        with patch.object(self.vault, 'organizations', later), patch.object(command.mail_relay, 'saved', lambda root: {}):
            text = self.run_it('apply', '1', '1')
        self.assertIn('Vaultwarden needs an organization for the shared passwords.', text)
        self.assertIn('https://mailpit.example.com', text)
        answers = [[], [], [{'id': 'o', 'name': 'Company'}]]
        self.save(ANA, BOR, {'id': 'p-3', 'name': 'Cene', 'email': 'cene@example.com', 'groups': []}, {'id': 'p-4', 'name': 'Dan', 'email': 'dan@example.com', 'groups': []}, {'id': 'p-5', 'name': 'Eva', 'email': 'eva@example.com', 'groups': []})
        with patch.object(self.vault, 'organizations', lambda: answers.pop(0)):
            text = self.run_it('apply', '1', '1', '1')
        self.assertEqual(text.count('✗ There is no organization in the account ana@example.com yet'), 1, 'not before the person said that it is done')
        self.assertIn('This can take up to 3 minutes.', text)
        self.assertIn('The accounts of Eva are ready (3 of 3)', text)
        self.vault.found = [{'id': 'a', 'name': 'One'}, {'id': 'b', 'name': 'Two'}]
        self.vault.people['ana@example.com']['status'] = 1
        self.assertIn('[2] Two', self.run_it('confirm', '2', '2', '2'))
        self.assertEqual(self.vault.log[-1], ('use', 'b'))

    def test_a_stopped_service_stops_the_work(self):
        with patch.object(command.services, 'is_running', lambda slug: slug != 'paperless'):
            self.assertIn('Paperless is not running. Start it first:', self.run_it('apply', stops=True))


class Owners(Case):
    CENE = {'id': 'p-3', 'name': 'Cene Example', 'email': 'cene@example.com', 'roles': ['owner'], 'groups': []}

    def test_the_first_owner(self):
        text = self.run_it('apply', 'owner', '2')
        self.assertIn('  ! New owner: Ana Example, ana@example.com\n    An owner sees every shared document and password, and all logins of this\n    server.\n\n'
                      '  [1] Yes, make this person an owner\n  [2] Cancel\n', text)
        self.assertNotIn('Owners now', text)
        self.assertIn('Nothing was changed.', text)
        self.assertEqual((self.cloud.log, self.told), ([], []))

    def test_a_new_owner_is_said_before_anything_changes_and_on_the_phone(self):
        self.run_it('apply', '1')
        self.told.clear()
        self.save(ANA, {**BOR, 'roles': ['owner']})
        text = self.run_it('apply', 'owner', '1', '1')
        self.assertIn('  ! New owner: Bor Žagar, bor@example.com\n', text)
        self.assertIn('    Owners now: Ana Example\n', text)
        self.assertLess(text.index('New owner'), text.index('These accounts change'))
        (level, title, body), = self.told
        self.assertEqual((level, title), ('warning', 'New owner on office'))
        self.assertRegex(body, r'^Bor Žagar, bor@example.com, added by \S+\.\nNot expected\? Check it on the server: mlsk people$')
        self.assertIn('✓ Everybody', self.run_it('apply'))
        self.save(ANA, {**BOR, 'roles': ['owner'], 'groups': ['accounting']})
        self.assertNotIn('New owner', self.run_it('apply', 'owner', '1'), 'he is one already')

    def test_more_at_once_and_one_that_did_not_work(self):
        self.save(ANA, self.CENE)
        text = self.run_it('apply', 'owner', '1', '1')
        self.assertIn('  [1] Yes, make these 2 people owners\n', text)
        self.assertEqual(len(self.told), 2)
        self.told.clear()
        self.save(ANA, self.CENE, {**BOR, 'roles': ['owner']})
        for service in (self.cloud, self.documents):
            service.broken = 'create'
        with patch.object(self.vault, 'give', side_effect=RuntimeError('no answer')):
            self.run_it('apply', 'owner', '1', '1', stops=True)
        self.assertEqual(self.told, [], 'he has no account yet')

    def test_the_plan_as_data(self):
        state = accounts.load(self.root)
        plan = accounts.Plan(people.load(self.root), state, [self.cloud], {'nextcloud': self.cloud.existing()})
        data = json.loads(json.dumps(plan.as_data()))
        self.assertEqual(data['version'], 1)
        self.assertEqual(data['new_owners'], [{'id': 'p-1', 'name': 'Ana Example', 'email': 'ana@example.com'}])
        self.assertEqual(data['missing'][1], {'id': 'p-2', 'name': 'Bor Žagar', 'services': ['vaultwarden', 'nextcloud']})


class Groups(Case):
    def setUp(self):
        super().setUp()
        self.run_it('apply', '1')
        for member in self.vault.people.values():
            member['status'] = 2

    def menu(self, *typed):
        screen, typed = io.StringIO(), iter(typed)
        with patch('builtins.input', lambda _='': next(typed)), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            people_command.show()
        self.assertEqual([*typed], [])
        return screen.getvalue()

    def test_what_somebody_remembers_after_a_change(self):
        tail = '    Change them on the websites where they are used, then in Vaultwarden:\n\n      Bank\n'
        groups = {'accounting': {'passwords': 'view'}, 'sales': {}}
        self.save(ANA, {**BOR, 'groups': ['accounting', 'sales']}, groups=groups)
        self.assertNotIn('remember', self.run_it('apply', '1'))
        self.save(ANA, {**BOR, 'groups': ['sales']}, groups=groups)
        text = self.run_it('apply', '1')
        self.assertIn('  ✓ The accounts of Bor Žagar are ready\n\n  ! Bor Žagar is not in accounting any more, but may still remember its shared\n    passwords.\n' + tail, text)
        self.save(ANA, {**BOR, 'groups': ['sales']}, groups={**groups, 'sales': {'passwords': 'none'}})
        self.assertIn('  ! Bor Žagar does not see the shared passwords of sales any more, but may still\n    remember them.\n' + tail, self.run_it('apply', '1'))
        self.save(ANA, {**BOR, 'roles': ['owner', 'it']}, groups=groups)
        self.run_it('apply', '1')
        self.save(ANA, {**BOR, 'roles': ['user']}, groups=groups)
        self.assertIn('Bor Žagar is not an owner or part of IT any more, but may still remember these shared passwords.', ' '.join(self.run_it('apply', '1').split()))
        with patch.object(self.vault, 'lost', lambda *_: ([], [])):
            self.save(ANA, BOR, groups=groups)
            self.assertNotIn('remember', self.run_it('apply', '1'), 'there was nothing to see')

    def test_another_name_changes_no_account(self):
        before, log = accounts.load(self.root), len(self.cloud.log)
        text = self.menu('4', '3', '1', 'Finance and Tax', '5')
        self.assertIn('  ✓ accounting is now Finance and Tax\n  Its folder, documents and passwords stay.\n', text)
        self.assertIn(('rename', 'accounting', 'Finance and Tax'), self.vault.log)
        data = people.load(self.root)
        self.assertEqual((list(data['groups']), data['people'][0]['groups'], data['groups']['Finance and Tax']['was']), (['Finance and Tax'], ['Finance and Tax'], ['accounting']))
        self.assertIn('✓ Everybody on the list has their accounts', self.run_it('apply'))
        self.assertEqual((accounts.load(self.root), len(self.cloud.log)), (before, log + 1), 'only the groups are looked at')
        self.save(ANA | {'groups': ['Finance and Tax']}, {**BOR, 'groups': ['Finance and Tax']}, groups=data['groups'])
        self.run_it('apply', '1')
        self.assertEqual(self.cloud.log[-1], ('change', 'bor.zagar', ['user', 'it'], ['accounting'], []))
        self.assertEqual(self.vault.names, {'accounting': 'Finance and Tax'})
        self.assertEqual([item['text'] for item in history.load(self.root, history.PEOPLE) if item['event'].startswith('group.')][-1], 'new name of the group, before it was accounting')
        self.assertNotIn('new groups', str([item['text'] for item in history.load(self.root, history.PEOPLE) if item['subject']['id'] == 'p-1']))

    def test_a_name_that_somebody_else_had(self):
        data = people.rename_group(people.load(self.root), 'accounting', 'Finance')
        again = people.rename_group(people.rename_group(data, 'Finance', 'Money'), 'Money', 'accounting')
        self.assertEqual(people.group_key(again['groups'], 'accounting'), 'accounting')
        self.assertEqual(people.parse(people.dump(again)), again)
        with self.assertRaisesRegex(people.Problems, 'The group Finance had the name accounting before. Choose another name for the other group'):
            people.checked({**data, 'groups': {**data['groups'], 'accounting': {}}})

    def test_a_vault_that_does_not_open_changes_nothing(self):
        with patch.object(self.vault, 'rename_group', side_effect=vault_people.VaultError('no answer')), self.assertRaises(vault_people.VaultError):
            self.menu('4', '3', '1', 'Finance')
        self.assertEqual(list(people.load(self.root)['groups']), ['accounting'])

    def test_a_group_that_goes_says_what_happens_to_its_folder(self):
        self.assertIn('  The folder accounting stays in Nextcloud. After mlsk people apply, only owners\n  can open it.\n', self.menu('4', '4', '1', '5'))

    def test_the_passwords_of_the_server_that_somebody_remembers(self):
        made, pihole = [], SimpleNamespace(ID='pihole', LABEL='Pi-hole')
        for answer, expected in (('1', [['Pi-hole']]), ('2', [])):
            made.clear()
            self.save(ANA, BOR)
            with patch.object(self.vault, 'lost', lambda *_: ([], [])):
                self.run_it('apply', '1') if answer == '2' else None
            with patch.object(command.passwords, 'offered', lambda: [pihole]), patch.object(command.passwords, 'change', lambda modules: made.append([module.LABEL for module in modules]) or modules), \
                    patch.object(command.vault_sync, 'save_changed') as save, patch.object(self.vault, 'known_passwords', lambda *_: ([], ['Mailpit', 'Pi-hole']), create=True):
                for member in self.vault.people.values():
                    member['status'] = 2
                text = self.run_it('remove', '1', answer, name='Bor Žagar')
            self.assertIn('  melSanKel does not change the passwords of these services: Mailpit\n\n  New passwords for Pi-hole?\n\n  [1] Change them now (recommended)\n  [2] I will do it myself\n', text)
            self.assertEqual((made, save.called), (expected, answer == '1'))
            self.assertEqual('    mlsk password change pihole\n' in text, answer == '2')

    def test_own_applications_are_named_when_somebody_leaves(self):
        file = self.root / '_lab/apps.json'
        file.write_text(json.dumps([*json.loads(file.read_text()), {'slug': 'gitea', 'name': 'Gitea', 'url': 'https://gitea.example.com', 'deployment': 'deployed'},
                                    {'slug': 'later', 'name': 'Later', 'url': 'https://later.example.com', 'deployment': 'saved'}]))
        text = self.run_it('remove', '1', name='Bor Žagar')
        self.assertIn('  ! These applications have their own accounts. If Bor Žagar has one there,\n    remove it:\n\n    Gitea  https://gitea.example.com\n', text)
        self.assertNotIn('Later', text)


class Leaving(Case):
    def setUp(self):
        super().setUp()
        self.run_it('apply', '1')

    def test_confirm(self):
        self.vault.people['bor@example.com']['status'] = 1
        self.vault.people['ana@example.com']['status'] = 2
        text = self.run_it('confirm', '1')
        self.assertIn('  Accepted, 1 person. Confirm them, so they get the shared passwords:\n\n  [1] Bor Žagar  bor@example.com\n  [2] Not now\n\n  Who gets the shared passwords?\n', text)
        self.assertIn('  ✓ Bor Žagar has the shared passwords\n', text)
        self.assertEqual(self.vault.people['bor@example.com']['status'], 2)
        self.vault.people['bor@example.com']['status'] = 0
        self.run_it('confirm', '1')
        self.assertIn(('again', 'bor@example.com'), self.vault.log)

    def test_confirming_more_people_at_once(self):
        for typed, statuses in (('3', (2, 2)), ('1 2', (2, 2)), ('2', (1, 2)), ('4', (1, 1))):
            for address in ('ana@example.com', 'bor@example.com'):
                self.vault.people[address]['status'] = 1
            text = self.run_it('confirm', typed)
            self.assertIn('  [1] Ana Example  ana@example.com\n  [2] Bor Žagar    bor@example.com\n  [3] All of them\n  [4] Not now\n\n  Who gets the shared passwords? You can enter more numbers, for example 1 2.\n', text)
            self.assertEqual(tuple(self.vault.people[address]['status'] for address in ('ana@example.com', 'bor@example.com')), statuses, typed)
            self.assertEqual('Ana Example, Bor Žagar: the shared passwords are open to them' in text, statuses == (2, 2))
        for address in ('ana@example.com', 'bor@example.com'):
            self.vault.people[address]['status'] = 0
        text = self.run_it('confirm', '1')
        self.assertIn('  Not accepted yet, 2 people:\n\n  Ana Example  ana@example.com\n  Bor Žagar    bor@example.com\n\n  An invitation is valid for five days.\n\n  [1] Send the invitations again\n  [2] Choose who gets it again\n  [3] Not now\n', text)
        self.assertEqual([entry for entry in self.vault.log if entry[0] == 'again'], [('again', 'ana@example.com'), ('again', 'bor@example.com')])

    def test_remove_and_give_away(self):
        self.vault.people['bor@example.com']['status'] = 2
        text = self.run_it('remove', '1', name='bor žagar')
        self.assertIn('Bor Žagar loses access to Nextcloud, Paperless and Vaultwarden, also to the personal vault.', ' '.join(text.split()))
        self.assertIn('  Nothing is deleted yet. To delete everything later: mlsk people delete\n\n  [1] Remove access\n  [2] Cancel\n', text)
        self.assertEqual(self.page.log, ['on', 'lock u-p-2', 'off'])
        self.assertIn('  ✓ Bor Žagar has no access any more\n  Bor\'s link for people outside is deleted.\n\n  ! Bor Žagar may still remember these shared passwords.\n    Change them on the websites where they are used, then in Vaultwarden:\n\n      Bank\n      Supplier portal\n', text)
        self.assertIn('  ! Bor Žagar may still remember the passwords of these services of the server:\n\n      Pi-hole\n', text)
        self.assertIn('  If Bor Žagar has a device in Tailscale, remove it there too:\n', text)
        self.assertEqual([person['name'] for person in people.load(self.root)['people']], ['Ana Example'])
        self.assertNotIn('bor@example.com', self.vault.people)
        self.assertIn('✓ Everybody on the list has their accounts', self.run_it('apply'))
        text = self.run_it('delete', '1', '1', name='Bor Žagar')
        self.assertIn('  What happens to the files and documents of Bor Žagar?\n\n  [1] Give them to another person\n  [2] Delete them\n  [3] Cancel\n', text)
        self.assertEqual(self.documents.log[-1], ('delete', 'bor.zagar', 'ana.example'))
        self.assertIn(('forget', 'p-2'), self.vault.log)
        self.assertIn('The personal vault of Bor Žagar is deleted too. Nobody can open it, and it cannot be brought back.', ' '.join(text.split()))
        self.assertEqual(self.page.log[3:], ['on', 'delete u-p-2', 'off'])
        self.assertTrue(accounts.load(self.root)['p-2']['deleted'], 'what he had is still known, an old backup holds it')
        self.assertIn('There is nobody.', self.run_it('delete', name='Bor Žagar', stops=True))

    def test_cloudflare_still_has_the_address(self):
        for server, expected in (('smtp.mx.cloudflare.net', True), ('smtp.example.com', False)):
            self.setUp()
            self.run_it('remove', '1', name='Bor Žagar')
            with patch.object(command.mail_relay, 'saved', lambda root: {'sender': 'office@example.com', 'server': server}):
                text = self.run_it('delete', '1', '1', name='Bor Žagar')
            self.assertEqual('  Cloudflare still has the address of Bor. Delete it there:\n  Email Routing > Destination addresses\n' in text, expected)

    def test_the_history_of_a_person(self):
        self.vault.people['bor@example.com']['status'] = 1
        self.run_it('confirm', '1', '2')
        self.cloud.broken = 'close'
        self.run_it('remove', '1', name='Bor Žagar', stops=True)
        self.cloud.broken = ''
        self.run_it('apply', '1')
        self.run_it('delete', '1', '1', name='Bor Žagar')
        lines = [(item['text'], item['result']) for item in history.load(self.root, history.PEOPLE) if item['subject']['id'] == 'p-2']
        self.assertEqual(lines, [('added to the list: user, it', 'done'), ('account made in Vaultwarden, Nextcloud, Paperless', 'done'), ('confirmed in Vaultwarden', 'done'),
                                 ('taken off the list', 'done'), ('still has access to Nextcloud', 'failed'), ('lost access everywhere', 'done'), ('files given to Ana Example', 'done')])

    def test_delete_needs_the_name(self):
        self.assertIn('mlsk people remove "Bor Žagar"', self.run_it('delete', name='Bor Žagar', stops=True))
        self.run_it('remove', '1', name='bor@example.com')
        self.assertIn('Nothing was changed.', self.run_it('delete', '2', '', name='Bor Žagar'))
        self.assertIn('bor.zagar', self.cloud.users)
        self.run_it('delete', '2', 'bor', name='Bor Žagar')
        self.assertEqual(self.cloud.log[-1], ('delete', 'bor.zagar', None))

    def test_a_removal_that_stops_halfway_goes_on(self):
        self.cloud.broken = 'close'
        text = self.run_it('remove', '1', name='Bor Žagar', stops=True)
        self.assertIn('Bor Žagar still has access there. Try it again with: mlsk people apply', ' '.join(text.split()))
        self.assertFalse(self.documents.users['bor.zagar']['active'])
        self.cloud.broken = ''
        self.assertIn('✓ Bor Žagar has no access any more', self.run_it('apply', '1'))

    def test_the_last_owner_and_the_own_account(self):
        self.assertIn('Make somebody else the owner first', self.run_it('remove', name='Ana Example', stops=True))
        self.save(ANA, {**BOR, 'roles': ['owner']})
        self.assertIn('Another owner has to do this.', self.run_it('remove', '1', name='Ana Example', stops=True))
        self.assertEqual(len(people.load(self.root)['people']), 2)
        self.assertTrue(self.cloud.users['ana.example']['active'])

    def test_a_new_address_does_not_leave_the_old_membership_open(self):
        self.save(ANA, {**BOR, 'email': 'new@example.com'})
        self.run_it('apply', '1')
        self.assertEqual(set(self.vault.people), {'ana@example.com', 'bor@example.com'}, 'no second membership; the address in the vault is changed by the person')
        self.vault.people['bor@example.com']['email'] = 'other@example.com'
        self.run_it('remove', '1', name='new@example.com')
        self.assertEqual(set(self.vault.people), {'ana@example.com'})

    def test_somebody_comes_back(self):
        self.run_it('remove', '1', name='Bor Žagar')
        self.save(ANA, BOR)
        self.run_it('apply', '1')
        self.assertTrue(self.cloud.users['bor.zagar']['active'])
        self.assertNotIn('closed', accounts.load(self.root)['p-2'])
        self.assertEqual(self.page.log[3:], ['on', 'unlock u-p-2', 'off'])

    def test_somebody_comes_back_with_another_address(self):
        """Found with the real services: a second account was made, and the files stayed in the first."""
        self.run_it('remove', '1', name='Bor Žagar')
        self.save(ANA, {**BOR, 'email': 'bor@new.example.com'})
        self.run_it('apply', '1')
        self.assertTrue(self.cloud.users['bor.zagar']['active'])
        self.assertNotIn('bor.zagar2', self.cloud.users)

    def test_a_vault_that_stays_open_is_said_and_tried_again(self):
        self.page.broken = True
        text = self.run_it('remove', '1', name='Bor Žagar', stops=True)
        self.assertIn('Bor Žagar, Vaultwarden: no answer', text)
        self.assertNotIn('has no access any more', text)
        self.page.broken = False
        self.assertIn('✓ Bor Žagar has no access any more', self.run_it('apply', '1'))
        self.assertEqual(self.page.log[-2:], ['lock u-p-2', 'off'])

    def test_the_account_that_is_signed_in_is_never_locked(self):
        self.vault.people['bor@example.com']['userId'] = 'u-p-1'
        self.assertIn('This is the account you are signed in with', self.run_it('remove', '1', name='Bor Žagar', stops=True))
        self.assertNotIn('lock u-p-1', self.page.log)

    def test_somebody_who_is_added_anew_is_the_same_person(self):
        self.run_it('remove', '1', name='Bor Žagar')
        self.save(ANA, {**BOR, 'id': 'p-9'})
        self.run_it('apply', '1')
        self.assertEqual(people.load(self.root)['people'][1]['id'], 'p-2')
        self.assertIn('mlsk people remove "Bor Žagar"', self.run_it('delete', name='Bor Žagar', stops=True), 'the account in use is not deleted')
        self.assertTrue(self.cloud.users['bor.zagar']['active'])

    def test_the_name_of_a_deleted_account_is_not_given_away(self):
        self.run_it('remove', '1', name='Bor Žagar')
        self.run_it('delete', '2', 'bor', name='Bor Žagar')
        self.save(ANA, {**BOR, 'id': 'p-9'})
        self.run_it('apply', '1')
        self.assertIn('bor.zagar2', self.cloud.users)

    def times(self, identifier, **changed):
        state = accounts.load(self.root)
        for key, value in changed.items():
            if key in ('closed', 'deleted'):
                state[identifier][key] = value
            else:
                for part in ('services', 'gone'):
                    for item in state[identifier].get(part, {}).values():
                        item[key] = value
        accounts.save(self.root, state)

    def test_an_older_copy_of_one_service_brings_the_account_back(self):
        self.run_it('remove', '1', name='Bor Žagar')
        self.run_it('delete', '2', 'bor', name='Bor Žagar')
        self.times('p-1', made='20260101T000000Z', since='20260101T000000Z')
        self.times('p-2', made='20260101T000000Z', closed='20260601T000000Z', deleted='20260601T000000Z')
        self.assertEqual(accounts.lost_after(self.root, '20260701T000000Z'), {}, 'he was gone already')
        self.assertEqual(accounts.lost_after(self.root, '20251201T000000Z'), {}, 'he was not there yet')
        self.assertEqual(accounts.lost_after(self.root, '20260501T000000Z'), {'p-2': 'Bor Žagar'})
        self.assertFalse(accounts.restored(self.root, '20260701T000000Z', 'nextcloud'))
        self.assertTrue(accounts.restored(self.root, '20260501T000000Z', 'nextcloud'))
        self.cloud.users['bor.zagar'] = {'active': True, 'email': 'bor@example.com'}
        text = self.run_it('remove', '1', name='Bor Žagar')
        self.assertIn('  Bor Žagar loses access to Nextcloud.\n', text)
        self.assertFalse(self.cloud.users['bor.zagar']['active'])
        self.assertIn('✓ The files and documents of Bor Žagar are deleted', self.run_it('delete', '2', 'bor', name='Bor Žagar'))

    def test_rights_that_changed_after_the_copy_are_set_again(self):
        self.save({**ANA, 'groups': []}, BOR, groups={})
        self.run_it('apply', '1')
        self.assertTrue(accounts.restored(self.root, '20260501T000000Z', 'nextcloud'))
        self.assertIn('  Ana Example  Nextcloud\n  Bor Žagar    Nextcloud\n', self.run_it('apply', '1'))
        self.assertIn(('change', 'ana.example', ['owner'], [], ['accounting']), self.cloud.log[-2:], 'the old group is still known')

    def test_the_menu_uses_the_same_way(self):
        screen = io.StringIO()
        typed = iter(['3', '2', '1'])
        with patch('builtins.input', lambda _='': next(typed, None) or (_ for _ in ()).throw(EOFError)), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            people_command.show()
        self.assertIn('Bor Žagar has no access any more', screen.getvalue())

    def test_the_password_is_asked_only_when_there_is_something_to_do(self):
        data, signed_in = self.root / 'vaultwarden/data', []
        data.mkdir(parents=True)

        @contextlib.contextmanager
        def opened(*_reason):
            signed_in.append(1)
            yield {}, 'https://vault.example.com'

        def go(statuses, *typed):
            signed_in.clear()
            (data / 'db.sqlite3').unlink(missing_ok=True)
            with contextlib.closing(sqlite3.connect(data / 'db.sqlite3')) as database:
                database.execute('create table users_organizations(uuid, status)')
                database.executemany('insert into users_organizations values(?, ?)', statuses.items())
                database.commit()
            for address, status in zip(('ana@example.com', 'bor@example.com'), statuses.values()):
                self.vault.people[address]['status'] = status
            with patch.object(vault_sync, 'opened', opened):
                return self.run_it('confirm', *typed), len(signed_in)
        text, asked = go({'m-p-1': 2, 'm-p-2': 2})
        self.assertEqual((text.strip(), asked), ('✓ Everybody is confirmed', 0))
        self.assertEqual(go({'m-p-1': 0, 'm-p-2': 0}, '3')[1], 0, 'nobody accepted and nothing is sent')
        self.vault.log.clear()
        self.assertEqual(go({'m-p-1': 0, 'm-p-2': 0}, '2', '2')[1], 1)
        self.assertEqual(self.vault.log[-1], ('again', 'bor@example.com'), 'only the chosen one')
        text, asked = go({'m-p-1': 1, 'm-p-2': 0}, '1', '2')
        self.assertEqual((asked, self.vault.people['ana@example.com']['status']), (1, 2))
        self.assertIn('Not accepted yet, 1 person:', text)
        self.assertEqual(go({'another': 1, 'm-p-2': 0}, '2', '2')[1], 1, 'somebody is not found there, so Vaultwarden itself is asked')

    def test_somebody_new_who_waits_is_said(self):
        def reading(*who):
            return watch.Reading('people', 'people', 'People', 'warning' if who else 'ok', ', '.join(who), who=who)
        entry, message = watch.step(reading('Ana'), None, 0)
        self.assertTrue(message)
        entry, message = watch.step(reading('Ana'), entry, 1)
        self.assertIsNone(message)
        entry, message = watch.step(reading('Ana', 'Bor'), entry, 2)
        self.assertEqual(message[1], 'Ana, Bor')
        entry, message = watch.step(reading('Bor'), entry, 3)
        self.assertIsNone(message, 'one of them is confirmed')

    def test_the_watch_says_who_waits(self):
        data = self.root / 'vaultwarden/data'
        data.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(data / 'db.sqlite3')) as database:
            database.executescript("create table users(uuid, email); create table users_organizations(uuid, user_uuid, status); insert into users values('u','BOR@example.com'),('x','other@example.com');"
                                   "insert into users_organizations values('m-p-2','u',1),('m','x',1);")
        reading, = plugins.get('services', 'vaultwarden').watch(self.root, 0, watch.Reading)
        self.assertEqual((reading.state, reading.detail), ('warning', 'Bor Žagar accepted the invitation and waits for the shared passwords.'))


class Rights(Case):
    def test_the_question_of_a_group(self):
        screen, typed = io.StringIO(), iter(['4', '2', '1', '1', '2', '3', '5'])
        with patch('builtins.input', lambda _='': next(typed)), contextlib.redirect_stdout(screen):
            people_command.show()
        self.assertIn('  What can accounting do with its shared files?\n\n  [1] Only look\n  [2] Look and change\n  [3] Look, change and share (recommended)\n      Its people can invite others to a folder, also from other groups.\n  [4]', screen.getvalue())
        self.assertEqual(screen.getvalue().count('(recommended)'), 1, 'only for the files')
        self.assertEqual(people.load(self.root)['groups']['accounting'], {'files': 'view', 'documents': 'edit', 'passwords': 'manage'})

    def test_a_new_group_says_who_looks_in(self):
        screen, typed = io.StringIO(), iter(['4', '1', 'Sales', '2', '2', '1', '5'])
        with patch('builtins.input', lambda _='': next(typed)), contextlib.redirect_stdout(screen):
            people_command.show()
        self.assertIn('  ✓ The group Sales is on the list\n  Owners can look into the folder of every group.\n', screen.getvalue())

    def test_user_names(self):
        self.assertEqual([accounts.user_name(*item, taken) for *item, taken in (('Žiga Čuček', 'z@x.si', ()), ('Ana Example', 'a@x.si', {'ana.example'}), ('李', 'li.wei@x.si', ()))], ['ziga.cucek', 'ana.example2', 'li.wei'])

    def test_nextcloud_takes_a_person_out_of_a_group_that_is_gone(self):
        module, said = plugins.get('services', 'nextcloud'), []
        with patch.object(module, 'occ', lambda *args, **more: said.append(args) or ''), patch.object(module, '_json', lambda *args: {'groups': ['everybody', 'sales', 'choir', 'admin']}):
            module.Accounts().change('ana', accounts.spec(ANA), ['sales'])
        self.assertEqual([args for args in said if args[0].startswith('group')], [('group:adduser', 'accounting', 'ana'), ('group:adduser', 'owners', 'ana'),
                         ('group:removeuser', 'admin', 'ana'), ('group:removeuser', 'sales', 'ana')], 'a group that somebody made in Nextcloud stays')

    def test_it_administers_nothing(self):
        module, said = plugins.get('services', 'nextcloud'), []
        with patch.object(module, 'occ', lambda *args, **more: said.append(args) or ''), patch.object(module, '_json', lambda *args: {'groups': ['everybody', 'admin']}):
            module.Accounts().change('ana', {**accounts.spec(ANA), 'roles': ['it'], 'groups': []}, [])
        self.assertEqual([args for args in said if args[0].startswith('group')], [('group:removeuser', 'admin', 'ana')])

    def test_half_a_letter_is_asked_again(self):
        import interaction
        answers = iter([UnicodeDecodeError('utf-8', b'1\xc5', 1, 2, 'unexpected end of data'), '1'])

        def typed(_=''):
            value = next(answers)
            if isinstance(value, Exception):
                raise value
            return value
        screen = io.StringIO()
        with patch('builtins.input', typed), contextlib.redirect_stdout(screen):
            self.assertEqual(interaction.choice(('1', '2')), '1')
        self.assertIn('That was not readable. Type it again.', screen.getvalue())

    def test_no_password_in_a_list_of_processes(self):
        module, seen = plugins.get('services', 'nextcloud'), []
        with patch.object(module.subprocess, 'run', lambda argv, **more: seen.append((argv, more)) or SimpleNamespace(returncode=0, stdout='', stderr='')):
            module.Accounts().create('ana', accounts.spec(ANA), 'the-secret')
        self.assertNotIn('the-secret', ' '.join(seen[0][0]))
        self.assertEqual(seen[0][1]['env']['OC_PASS'], 'the-secret')


class Organization(unittest.TestCase):
    """What goes to the Bitwarden CLI and to Vaultwarden."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / 'data.json').write_text(json.dumps({'global_account_activeAccountId': 'u1', 'user_u1_token_accessToken': 'a.b.c', 'user_old_token_accessToken': 'x.y.z'}))
        self.made, self.sent, self.collections, self.users = [], [], [{'id': 'theirs', 'externalId': None}, {'id': 'c1', 'externalId': 'melsankel-company'}], []

        def cli(args, env, input_text=None, ok=True):
            answer = ''
            if args == ['status']:
                answer = '{"userEmail": "ana@example.com"}'
            elif args[:2] == ['list', 'org-collections']:
                answer = json.dumps(self.collections)
            elif args[0] == 'create':
                self.made.append((args[1], json.loads(base64.b64decode(input_text))))
                answer = json.dumps({'id': f'new{len(self.made)}'})
            elif args[:2] == ['list', 'items']:
                answer = json.dumps([{'name': 'Bank', 'collectionIds': ['c1']}, {'name': 'Nextcloud', 'collectionIds': ['new1']}, {'name': 'Hidden', 'collectionIds': ['theirs']}])
            return SimpleNamespace(stdout=answer, returncode=0)

        def opener(request, **_):
            self.sent.append((request.method, request.full_url.split('/api')[1], json.loads(request.data) if request.data else None, request.headers['Authorization']))
            if request.method == 'DELETE':
                raise urllib.error.HTTPError(request.full_url, 400, 'no', {}, io.BytesIO(b'{"message":"Not the last owner"}'))
            return contextlib.closing(io.BytesIO(json.dumps({'data': self.users}).encode()))
        item = patch.object(vault_people, 'cli', cli)
        item.start()
        self.addCleanup(item.stop)
        self.vault = vault_people.Vault({'BITWARDENCLI_APPDATA_DIR': folder.name}, 'https://vault.example.com', opener)
        self.vault.use({'id': 'o'})

    def test_an_invitation_with_only_the_own_and_the_shared_collections(self):
        self.assertEqual(self.vault.give(BOR, {'owner': False, 'it': True, 'groups': {'sales': 'view'}})[0], 'invited')
        method, path, body, sign_in = next(item for item in self.sent if item[0] == 'POST')
        self.assertEqual((method, path, sign_in, body['emails'], body['type']), ('POST', '/organizations/o/users/invite', 'Bearer a.b.c', ['bor@example.com'], 2))
        self.assertEqual([(item['id'], item['readOnly'], item['manage']) for item in body['collections']], [('new1', False, False), ('c1', True, False), ('new2', False, False), ('new3', True, False)])
        self.assertEqual([value['externalId'] for _, value in self.made], ['melsankel-person-p-2', 'melsankel-it', 'melsankel-group-sales'])

    def test_a_change_keeps_what_somebody_gave_by_hand(self):
        old = {'readOnly': True, 'hidePasswords': False, 'manage': False}
        self.users.append({'id': 'm', 'email': 'BOR@example.com', 'type': 0, 'status': 2, 'collections': [{'id': 'theirs', **old}, {'id': 'c1', **old}]})
        self.assertEqual(self.vault.give(BOR, {'owner': False, 'it': False, 'groups': {}}), ('member', 'm'))
        method, path, body, _ = self.sent[-1]
        self.assertEqual((method, path, body['type'], [item['id'] for item in body['collections']]), ('PUT', '/organizations/o/users/m', 2, ['theirs', 'new1', 'c1']))

    def test_an_invitation_to_a_wrong_address_is_taken_back(self):
        self.users.append({'id': 'm', 'email': 'wrong@example.com', 'type': 2, 'status': 0, 'collections': []})
        with patch.object(self.vault, 'remove', lambda member: self.users.clear()):
            self.assertEqual(self.vault.give(BOR, {'owner': False, 'it': False, 'groups': {}}, ['m'])[0], 'invited')
        self.assertEqual([item[2]['emails'] for item in self.sent if item[0] == 'POST'], [['bor@example.com']])

    def test_the_own_account_is_never_changed(self):
        self.users.append({'id': 'm', 'email': 'ana@example.com', 'type': 0, 'status': 2, 'collections': []})
        self.assertEqual(self.vault.give(ANA, {'owner': True, 'it': False, 'groups': {}}), ('member', 'm'))
        self.assertEqual({item[0] for item in self.sent}, {'GET'})

    def test_the_logins_of_the_server_move_and_nothing_else_does(self):
        ours, calls = {'folderId': 'f', 'notes': vault_sync.REPOSITORY}, []
        items = [{'id': 'pihole', **ours}, {'id': 'moved', **ours, 'organizationId': 'o'}, {'id': 'own', 'folderId': 'f', 'notes': None}, {'id': 'elsewhere', 'notes': vault_sync.REPOSITORY}]
        before = vault_people.cli

        def cli(args, env, input_text=None, ok=True):
            if args[0] == 'move':
                calls.append((args, json.loads(base64.b64decode(input_text))))
            answer = {('list', 'folders'): [{'id': 'f', 'name': 'melSanKel'}], ('list', 'items'): items}.get(tuple(args))
            return before(args, env, input_text) if answer is None else SimpleNamespace(stdout=json.dumps(answer), returncode=0)
        with patch.object(vault_people, 'cli', cli):
            self.assertEqual(self.vault.keep_server_logins(), 1)
        self.assertEqual(calls, [(['move', 'pihole', 'o'], ['new1'])])
        self.assertEqual(self.made[0][1]['externalId'], 'melsankel-server')
        self.assertNotIn('new1', [item['id'] for item in self.vault.wanted(BOR, {'owner': False, 'it': True, 'groups': {}})])

    def test_the_login_of_a_service_for_somebody_of_it(self):
        self.collections.append({'id': 's', 'externalId': 'melsankel-server'})
        items, calls, before = [{'id': 'i1', 'name': 'Pi-hole', 'collectionIds': ['s']}, {'id': 'i2', 'name': 'Beszel', 'collectionIds': ['s']}], [], vault_people.cli

        def cli(args, env, input_text=None, ok=True):
            return SimpleNamespace(stdout=json.dumps(items), returncode=0) if args[:2] == ['list', 'items'] else before(args, env, input_text)
        spec = {'owner': False, 'it': False, 'groups': {}, 'manages': ['pihole']}
        with patch.object(vault_people, 'cli', cli):
            rights = self.vault.wanted(BOR, spec)
            calls += [item[1:3] for item in self.sent if item[0] == 'PUT']
            self.assertEqual(calls, [('/ciphers/i1/collections-admin', {'collectionIds': ['s', 'new2']})], 'it stays in Server too')
            self.assertEqual(rights[-1], {'id': 'new2', **vault_people.RIGHTS['view']})
            self.assertEqual(self.made[1][1]['externalId'], 'melsankel-service-pihole')
            items[0]['collectionIds'] = ['s', 'new2']
            self.vault.wanted(BOR, spec)
            self.assertEqual(len([item for item in self.sent if item[0] == 'PUT']), 1)
            member = {'type': 2, 'collections': rights}
            self.assertEqual(self.vault.lost(BOR, member, {**spec, 'manages': []}), ([], ['Pi-hole']))
            self.assertEqual(self.vault.known_passwords(BOR, member), ([], ['Pi-hole']))
            with self.assertRaisesRegex(vault_people.VaultError, 'The login of UrBackup is not in Vaultwarden. Save it with mlsk vault sync'):
                self.vault.wanted(BOR, {**spec, 'manages': ['urbackup']})

    def test_passwords_that_somebody_knew(self):
        self.vault.collection('person-p-2', 'Bor')
        self.assertEqual(self.vault.known_passwords(BOR, {'type': 2, 'collections': [{'id': 'c1'}, {'id': 'new1'}]}), (['Bank'], []))
        self.assertEqual(self.vault.known_passwords(BOR, {'type': 0, 'collections': []}), (['Bank', 'Hidden'], []))

    def test_a_refusal_is_said(self):
        with self.assertRaisesRegex(vault_people.VaultError, 'Not the last owner'):
            self.vault.remove({'id': 'm'})


class TwoStep(unittest.TestCase):
    def test_the_code_is_asked_for_only_when_the_account_has_it(self):
        seen, typed = [], iter(['ana@example.com', 'master', '123 456'])

        def cli(args, env, input_text=None, ok=True):
            seen.append(args)
            if args == ['status']:
                return SimpleNamespace(stdout='{"status":"unauthenticated"}', stderr='', returncode=0)
            refused = args[0] == 'login' and '--code' not in args
            return SimpleNamespace(stdout='session\n', stderr='Login failed. No provider selected.' if refused else '', returncode=int(refused))
        with patch.object(vault_sync, 'cli', cli), patch.object(vault_sync, 'ask', lambda *_, **__: next(typed)), contextlib.redirect_stdout(io.StringIO()):
            env = {}
            self.assertEqual(vault_sync._sign_in('https://vault.example.com', env), 'session')
        self.assertEqual(seen[-1][-5:], ['--method', '0', '--code', '123456', '--raw'])
        self.assertNotIn('BW_MASTER_PASSWORD', env)


if __name__ == '__main__':
    unittest.main()
