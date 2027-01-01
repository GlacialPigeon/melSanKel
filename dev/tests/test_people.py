"""The list of people (`mlsk people`): the menu for one person, the file for many, and what is refused."""
import contextlib
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import interaction
import people
from cli import base
from cli import people as command

ANA = {'id': 'p-1', 'name': 'Ana Example', 'email': 'ana@example.com', 'roles': ['owner', 'it'], 'groups': []}
BOR = {'id': 'p-2', 'name': 'Bor Example', 'email': 'bor@example.com', 'groups': ['accounting']}
BOTH = {'groups': {'accounting': {}}, 'people': [ANA, BOR]}


class Case(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / '_lab').mkdir()
        for item in (patch.object(base, 'ROOT', self.root), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.start()
            self.addCleanup(item.stop)

    def menu(self, *typed, run=None):
        screen, typed = io.StringIO(), [*typed]

        def answer(_prompt=''):
            if not typed:
                raise EOFError
            return typed.pop(0)
        with patch('builtins.input', answer), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            (run or command.show)()
        self.assertEqual(typed, [])
        self.assertTrue(all(len(line) <= 80 for line in screen.getvalue().splitlines()), screen.getvalue())
        return screen.getvalue()

    def problems(self, data):
        with self.assertRaises(people.Problems) as caught:
            people.checked(data)
        return list(caught.exception.found)


class Menu(Case):
    def test_the_first_person_and_a_group(self):
        text = self.menu('2', 'accounting', '1', 'Ana Example', 'ana@example.com', '1', '3 2', '1')
        self.assertIn('PEOPLE\n──────\n\n  Nobody is on the list yet. The list is optional.', text)
        self.assertIn('  [1] Add a person\n  [2] Add a group\n  [3] Go back\n', text)
        self.assertIn('  What is this person? You can enter more numbers, for example 1 2.\n\n  [1] User\n      Uses the services.\n  [2] IT\n'
                      '      Looks after the services that you choose. Does not see the files,\n      documents and passwords of others.\n  [3] Owner\n', text)
        self.assertIn('✗ The first person on the list must be an owner', text)
        self.assertIn('  Which groups? Enter the numbers, or nothing.\n\n  [1] accounting\n', text)
        self.assertIn('  ✓ Ana Example is on the list\n', text)
        self.assertIn('  Name         Role       Email            Groups\n  Ana Example  it, owner  ana@example.com  accounting\n\n'
                      '  ! Accounts are not made yet. When the list is ready, run: mlsk people apply\n\n  [1] Add a person\n  [2] Change a person\n  [3] Remove a person\n  [4] Groups\n  [5] Go back\n', text)
        saved = people.load(self.root)['people'][0]
        self.assertEqual((saved['roles'], saved['groups']), (['it', 'owner'], ['accounting']))
        self.assertRegex(saved['id'], r'^p-[0-9a-f]{8}$')
        self.assertEqual(stat.S_IMODE(people.path(self.root).stat().st_mode), 0o600)

    def test_the_line_above_the_menu_goes_when_the_accounts_are_right(self):
        import accounts
        people.save(self.root, {'groups': {}, 'people': [ANA]})
        data, state = people.load(self.root), {}
        person = data['people'][0]
        accounts.record(state, person, 'vaultwarden', user=person['email'], spec=accounts.vault_spec(data, person))
        accounts.save(self.root, state)
        with patch.object(base, 'apps', lambda: []):
            text = self.menu('5')
            self.assertNotIn('people apply', text)
            self.assertNotIn('Groups\n\n', text.split('[1]')[0])
            text = self.menu('4', 'Sales', '2', '1', '4', '1', '5')
        self.assertIn('A group is a team, for example Sales.', text)
        self.assertIn('! The accounts do not match this list yet. When the list is ready, run: mlsk people apply', ' '.join(text.split()))

    def test_a_group_that_needs_no_passwords(self):
        people.save(self.root, BOTH)
        with patch.object(base, 'apps', lambda: [{'slug': 'vaultwarden'}]):
            text = self.menu('4', '1', 'Sales', '4', '5')
        self.assertIn('  [4] Nothing, this group does not need it\n', text)
        self.assertNotIn('Owners can look into', text)
        self.assertEqual(people.load(self.root)['groups']['Sales'], {'passwords': 'none'})

    def test_the_user_name_is_shown(self):
        people.save(self.root, BOTH)
        with patch.object(base, 'apps', lambda: [{'slug': 'nextcloud'}, {'slug': 'paperless'}]):
            text = self.menu('1', 'Maj  Šalamun', 'maj@example.com', '1', '', '1', 'Maj Šalamun', 'maj2@example.com', '1', '', '5')
        self.assertIn('✓ Username for Nextcloud and Paperless: maj.salamun\n', text)
        self.assertIn('✓ Username for Nextcloud and Paperless: maj.salamun2\n', text)
        self.assertEqual(people.load(self.root)['people'][2]['name'], 'Maj Šalamun')

    def test_what_somebody_of_it_manages(self):
        people.save(self.root, BOTH)
        installed = [{'slug': slug} for slug in ('pihole', 'beszel', 'uptime-kuma', 'nginx-proxy-manager', 'wud', 'vaultwarden')]
        with patch.object(base, 'apps', lambda: installed):
            text = self.menu('1', 'Drago Example', 'drago@example.com', '2', '1 4', '', '5')
            self.assertIn('  Which services may Drago Example manage? Enter the numbers.\n\n  [1] Pi-hole\n  [2] Beszel\n  [3] Uptime Kuma\n'
                          '  [4] Nginx Proxy Manager  can send every address somewhere else\n  [5] What\'s Up Docker     can control the whole server\n'
                          '  [6] All of them\n  [7] None of them\n', text)
            self.assertEqual(people.load(self.root)['people'][2]['manages'], ['pihole', 'nginx-proxy-manager'])
            text = self.menu('2', '3', '5', '7', '5')
            self.assertIn('  [5] Manages: Pi-hole, Nginx Proxy Manager\n  [6] Go back\n', text)
            self.assertIn('manage? Now: Pi-hole, Nginx Proxy Manager\n', text)
            self.assertNotIn('manages', people.load(self.root)['people'][2])
            self.assertIn('  [5] Manages: none\n', self.menu('2', '3', '5', '6', '5'))
            self.assertEqual(len(people.load(self.root)['people'][2]['manages']), 5)
            self.assertNotIn('may Drago', self.menu('2', '3', '3', '1', '5'))
            self.assertNotIn('manages', people.load(self.root)['people'][2], 'no role it, no services')

    def test_manages_in_the_file(self):
        drago = {'name': 'Drago', 'email': 'd@example.com', 'roles': ['it'], 'manages': ['pi-hole', 'WUD']}
        self.assertEqual(people.checked({**BOTH, 'people': [*BOTH['people'], drago]})['people'][2]['manages'], ['pihole', 'wud'])
        for change, message in (({'manages': ['vaultwarden']}, 'Drago: the service vaultwarden is not known, use pihole, beszel'), ({'roles': ['user']}, 'Drago: only somebody with the role it can manage services'),
                                ({'manages': {'a': 1}}, 'Drago: write manages as')):
            with self.assertRaisesRegex(people.Problems, message):
                people.checked({**BOTH, 'people': [*BOTH['people'], {**drago, **change}]})

    def test_an_address_is_there_only_once(self):
        people.save(self.root, BOTH)
        text = self.menu('1', 'Cene', 'ANA@example.com', 'wrong', 'cene@example.com', '1', '', '5')
        self.assertIn('ANA@example.com is on the list already', text)
        self.assertIn('enter an address such as', text)
        self.assertEqual(people.load(self.root)['people'][2]['groups'], [])

    def test_change_and_remove(self):
        people.save(self.root, BOTH)
        self.menu('2', '2', '2', 'boris@example.com', '2', '2', '3', '2 1', '5')
        bor = people.load(self.root)['people'][1]
        self.assertEqual((bor['id'], bor['email'], bor['roles']), ('p-2', 'boris@example.com', ['user', 'it']), 'the id stays')
        text = self.menu('3', '1', '3', '2', '3', '1')
        self.assertIn('✗ The list needs an owner. Make somebody else the owner first', text)
        self.assertIn('✓ Bor Example is no longer on the list', text)
        self.assertEqual(people.load(self.root)['people'], [], 'the last one can go, the list is optional')

    def test_a_group_goes_and_its_people_stay(self):
        people.save(self.root, BOTH)
        text = self.menu('4', '4', '1', '5')
        self.assertIn('  accounting  1 person\n', text)
        self.assertEqual([(person['name'], person['groups']) for person in people.load(self.root)['people']], [('Ana Example', []), ('Bor Example', [])])


class File(Case):
    def edit(self, *versions, typed=()):
        versions = list(versions)
        with patch.object(command, '_editor', lambda: ['editor']), \
                patch.object(command.subprocess, 'run', lambda argv, check: Path(argv[1]).write_text(versions.pop(0) if versions[0] is not None else (versions.pop(0), Path(argv[1]).read_text())[1])):
            text = self.menu(*typed, run=command.edit)
        self.assertEqual([path.name for path in (self.root / '_lab').iterdir() if path.name not in ('people.yaml', 'history-people.jsonl')], [], 'no copy is left')
        return text

    def test_fifteen_people_at_once(self):
        text = 'groups:\n  - accounting\n  - Računovodstvo 2\npeople:\n  - {name: Šefica, email: boss@example.com, roles: owner}\n' + ''.join(
            f'  - name: Person {n}\n    email: person{n}@example.com\n    groups: [accounting]\n' for n in range(14))
        self.assertIn('✓ 15 people are on the list', self.edit(text))
        data = people.load(self.root)
        self.assertEqual((len({person['id'] for person in data['people']}), data['people'][5]['roles'], data['people'][0]['name']), (15, ['user'], 'Šefica'))
        self.assertEqual(people.checked(data), data, 'what is saved is read back the same')
        self.assertIn('Nothing was changed.', self.edit(None))

    def test_mistakes_are_all_named_and_the_list_stays(self):
        people.save(self.root, BOTH)
        before = people.path(self.root).read_text()
        bad = 'people:\n  - name: Ana\n    email: ana@example\n    roles: [boss]\n    groups: [sales]\n    phone: 1\n'
        text = ' '.join(self.edit(bad, 'people: [\n', typed=('1', '2')).split())
        for said in ('Ana: the email address is missing or not correct', 'Ana: the role boss is not known, use user, it, owner', 'Ana: the group sales is not in the list of groups',
                     'Ana: phone is not known here', 'The list needs an owner', 'is not written correctly', '[1] Correct it [2] Leave the list as it was'):
            self.assertIn(said, text)
        self.assertEqual(people.path(self.root).read_text(), before)

    def test_what_is_refused(self):
        twice = {**BOR, 'name': 'Other', 'email': 'BOR@example.com', 'id': 'p-3'}
        self.assertEqual(self.problems({**BOTH, 'people': [ANA, BOR, twice]}), ['BOR@example.com is on the list already'])
        self.assertEqual(self.problems({**BOTH, 'people': [ANA, {**BOR, 'id': 'p-1'}]}), ['Bor Example: this id belongs to somebody else, delete the line'])
        self.assertEqual(self.problems({'version': 2}), ['This version of the list is not known'])
        self.assertEqual(self.problems([]), ['The file needs the two parts groups and people'])
        for wrong in ('text', 5, [5], {'a': {'files': 'all'}}, {'a': {'money': 'view'}}, {'a/b': {}}, {'A': {}, 'a': {}}):
            self.assertTrue(self.problems({'groups': wrong}), wrong)
        for wrong in ('text', [5], [None], [{'name': 'x', 'email': 5, 'roles': 5, 'groups': {}}]):
            self.assertTrue(self.problems({'people': wrong}), wrong)
        for address in ('a b@example.com', 'a@b', '@example.com', 'a@example.com\nx', 'a@-x.com', 'ana@example.com,bor@example.com'):
            self.assertIsNotNone(people.email_problem(address), address)

    def test_rights_of_a_group_are_kept(self):
        data = {'groups': {'accounting': {'files': 'edit', 'passwords': 'view'}}, 'people': [ANA]}
        people.save(self.root, data)
        self.assertEqual(people.load(self.root)['groups'], data['groups'])

    def test_a_broken_file_is_no_crash(self):
        people.path(self.root).write_text('people: [')
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as said:
            command.show()
        self.assertIn('mlsk people edit', said.getvalue())

    def test_it_is_in_the_backup(self):
        import backup_inventory
        self.assertIn('people.yaml', backup_inventory.CONTROL_FILES)


class TheFile(unittest.TestCase):
    def test_a_person_written_like_the_example(self):
        text = people.dump(people.checked({'groups': {'Sales': {}}, 'people': [{'name': 'Ana', 'email': 'ana@example.com', 'roles': ['owner']}]}))
        more = text + '  - name: Bo Example\n    email: bo@example.com\n    roles: [user]\n    groups: [Sales]\n'
        self.assertEqual([person['name'] for person in people.parse(more)['people']], ['Ana', 'Bo Example'])
        with self.assertRaises(people.Problems) as raised:
            people.parse(more.replace('    roles: [user]', '\troles: [user]'))
        self.assertRegex(raised.exception.found[0], r'^Line \d+ starts with a tab\. Use spaces$')


    def test_a_whole_list_below_the_old_one(self):
        first = 'version: 1\ngroups:\n  Sales: {files: view}\n  Empty: {}\npeople:\n- name: Ana\n  email: ana@example.com\n  roles: [owner]\n'
        second = 'version: 1\ngroups:\n  Sales: {}\n  Accounting: {passwords: none}\npeople:\n  - name: Bo\n    email: bo@example.com\n    groups: [Sales]\n'
        data = people.parse(first + second)
        self.assertEqual([person['name'] for person in data['people']], ['Ana', 'Bo'], 'nobody is lost')
        self.assertEqual(data['groups'], {'Sales': {'files': 'view'}, 'Empty': {}, 'Accounting': {'passwords': 'none'}})
        self.assertEqual(len(people.parse('groups: {}\npeople: []\n' + first)['people']), 1, 'an empty part does not count')
        for text, wanted in ((first + second.replace('bo@', 'ana@'), 'ana@example.com is on the list already'),
                             (first + second.replace('Sales: {}', 'Sales: {files: edit}'), 'Line 11: files is there twice'),
                             (first + '  name: Bo\n', 'Line 9: name is there twice')):
            with self.assertRaises(people.Problems) as raised:
                people.parse(text)
            self.assertEqual(list(raised.exception.found), [wanted])
        with self.assertRaises(people.Problems) as raised:  # the same person twice, with the id
            people.parse(first.replace('- name', '- id: p-1\n  name') + '- id: p-1\n  name: Ana\n  email: ana@example.com\n')
        self.assertEqual(list(raised.exception.found), ['ana@example.com is on the list already'])
        self.assertEqual(people.parse(''), people.empty())
        self.assertEqual(people.parse(people.HEADER), people.empty())

    def test_the_example_at_the_top_is_right(self):
        lines = [line[1:] for line in people.HEADER.splitlines()]
        start = next(number for number, line in enumerate(lines) if line.strip() == 'groups:')
        text = '\n'.join(line for line in lines[start:-1] if ': ' in line and not line.startswith(' ' * 20) or line.rstrip().endswith(':'))
        text = '\n'.join(__import__('re').sub(r'( \{\}|\]) {3,}.*', r'\1', line) for line in text.splitlines() if 'melSanKel' not in line)
        data = people.checked({**__import__('yaml').safe_load(text.replace('[user]', '[owner]'))})
        self.assertEqual(data['groups']['accounting'], {'files': 'edit', 'documents': 'edit', 'passwords': 'none'})


class Many(Case):
    """Finding 113: with many people nobody is listed unasked."""
    def setUp(self):
        super().setUp()
        people.save(self.root, {'groups': {'Sales': {}, 'Warehouse': {}}, 'people': [ANA, {'name': 'Žiga Čuček', 'email': 'z@example.com', 'groups': ['Sales']},
                                *({'name': f'Person {n}', 'email': f'p{n}@example.com', 'groups': ['Warehouse']} for n in range(18))]})
        quiet = patch.object(command, '_accounts_line')
        quiet.start()
        self.addCleanup(quiet.stop)

    def test_the_menu_and_the_search(self):
        text = self.menu('2', 'xyz', 'person', 'zig', '1', '5', '5', '6')
        self.assertIn('\n  20 people: Warehouse 18, Sales 1\n\n  [1] Add a person\n', text)
        self.assertIn('✗ Nobody on the list has "xyz" in the name or the address', text)
        self.assertIn('18 people have that. Type more of the name.', text)
        self.assertIn('\n  [1] Žiga Čuček, z@example.com\n  [2] Go back\n', text)
        before, everybody = text.split('What do you want to change?')
        self.assertNotIn('Person 7', before)
        self.assertIn('Person 7', everybody)

    def test_enter_goes_back(self):
        self.assertIn('[5] Show everybody', self.menu('2', '', '6'))


class Numbers(Case):
    def test_more_numbers(self):
        for typed, wanted in (('3 1', ['1', '3']), ('1,3', ['1', '3']), ('2', ['2']), ('4', ['4'])):
            with patch('builtins.input', return_value=typed):
                self.assertEqual(interaction.choices(['1', '2', '3', '4'], alone=('4',)), wanted)
        for refused in ('5', '1 4', 'a', ''):
            with patch('builtins.input', side_effect=[refused, '1']), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(interaction.choices(['1', '2', '3', '4'], alone=('4',)), ['1'], refused)
        with patch('builtins.input', return_value=''):
            self.assertEqual(interaction.choices(['1'], optional=True), [])


if __name__ == '__main__':
    unittest.main()
