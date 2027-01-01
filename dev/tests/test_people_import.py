"""`mlsk people import FILE`: what a table from Excel may look like, and that nothing changes when something is wrong."""
import unittest
from unittest.mock import patch

import test_people
from test_people import ANA, BOTH
import people
import people_import
from cli import people as command

HEAD = 'name,email,roles,groups,manages\n'


def read(text, data=None, encoding='utf-8'):
    return people_import.Import(people.checked(BOTH if data is None else data), text.encode(encoding))


class Table(unittest.TestCase):
    def test_the_ways_excel_writes_it(self):
        for text, encoding in (('name,email\nŽiga Čuš,z@example.com\n', 'utf-8'), ('name;email\nŽiga Čuš;z@example.com\n', 'cp1250'), ('sep=;\r\nName;E-mail\r\nŽiga Čuš;z@example.com\r\n', 'utf-8-sig'),
                               ('name\temail\r\nŽiga Čuš\tz@example.com\r\n', 'utf-16'), ('name;email;roles\n\n Žiga  Čuš ; z@example.com ;\n;;\n', 'utf-8')):
            found = read(text, encoding=encoding)
            self.assertEqual(found.wrong, [], text)
            self.assertEqual([(person['name'], person['email'], person['roles'], person['groups']) for person in found.new], [('Žiga Čuš', 'z@example.com', ['user'], [])])

    def test_roles_groups_and_services(self):
        found = read(HEAD + 'Cene,cene@example.com,"User, IT","ACCOUNTING, Project North",Pi-hole\nDana,dana@example.com,,project north,\nBor,BOR@example.com,owner,Other,\n')
        self.assertEqual(found.wrong, [])
        self.assertEqual([(person['roles'], person['groups'], person.get('manages')) for person in found.new], [(['user', 'it'], ['Project North', 'accounting'], ['pihole']), (['user'], ['Project North'], None)])
        self.assertEqual(found.groups, {'Project North': {}}, 'not the one of somebody who is there already')
        self.assertEqual([(person['name'], person['roles']) for person in found.known], [('Bor Example', ['user'])], 'who is there stays as he is')
        self.assertEqual(found.data['people'][:2], people.checked(BOTH)['people'])
        self.assertEqual(found.members(), {'Project North': 2, 'accounting': 1})
        self.assertEqual(found.as_data()['new_groups'], ['Project North'])

    def test_what_is_wrong(self):
        found = read(HEAD + 'Laura,laura@example,,,\nMaj,maj@example.com,boss,,\n,eva@example.com,,,\nTom,TOM@example.com,,,\n\nTom,tom@example.com,,,\nIva,iva@example.com,,,pihole\nPia,pia@example.com,,a/b,\n'
                            'Example, Nik,nik@example.com,user,accounting,pihole\nZoran\x1b[2J,z@example.com,,,\nMissing,,,,\n')
        self.assertEqual(found.wrong, [
            (2, 'Laura: laura@example is not an email address'), (3, 'Maj: the role boss is not known, use user, it, owner'), (4, 'eva@example.com: the name is missing or too long'),
            (7, 'tom@example.com is also in line 5'), (8, 'Iva: only somebody with the role it can manage services'),
            (9, 'Group a/b: use letters, numbers, spaces and hyphens, at most 40'), (9, 'Pia: the group a/b is not in the list of groups'),
            (10, 'Example: there is more in this line than columns in the first line'), (11, 'There is a letter in this line that cannot be shown. Write the line again'),
            (12, 'Missing: the email address is missing or not correct')])
        self.assertEqual(found.data, people.checked(BOTH))

    def test_what_is_wrong_with_the_file(self):
        for text, wanted in (('', 'There are no people in the file'), ('name,email\n', 'There are no people in the file'), ('Ana,ana@example.com\n', 'The first line must name the columns: name, email, roles, groups, manages. Only name and email are needed'),
                             ('name,email,phone\nAna,ana@example.com,1\n', 'The column phone is not known here. Delete it, or use name, email, roles, groups, manages'), ('PK\x03', 'This is an Excel file. In Excel choose Save as and the type CSV UTF-8')):
            self.assertEqual(read(text).wrong, [(None, wanted)])
        self.assertEqual(read('name,email\nCene,cene@example.com\n', people.empty()).wrong, [(None, 'The list needs an owner. Write owner in the column roles of one person')])


class Command(test_people.Case):
    def setUp(self):
        super().setUp()
        people.save(self.root, BOTH)
        for name in ('_refresh_mail', '_refresh_services'):
            quiet = patch.object(command, name)
            quiet.start()
            self.addCleanup(quiet.stop)

    def run_import(self, text, *typed):
        file = self.root / 'people.csv'
        file.write_text(text, encoding='utf-8')
        return self.menu(*typed, run=lambda: command.import_file(str(file)))

    def many(self, count=50):
        return HEAD + 'Dana Example,dana@example.com,owner,,\nCene Example,cene@example.com,it,,"Pi-hole, Beszel"\nAna Example,ana@example.com,,,\n' + ''.join(
            f'Person {n},p{n}@example.com,,{"Sales" if n % 2 else "accounting"},\n' for n in range(count - 3))

    def test_fifty_people(self):
        text = self.run_import(self.many(), '2', '1')
        before, everybody = text.split('[2] Show everybody', 1)
        self.assertNotIn('Person 7', before)
        self.assertLess(len(before.splitlines()), 22)
        for part in ('50 people in the file', 'New            49', 'Already there  1, not changed', 'accounting 24, Sales 23', 'New groups     Sales', 'Owner  Dana Example  dana@example.com', 'IT     Cene Example  cene@example.com  Pi-hole, Beszel', '[1] Add 49 people'):
            self.assertIn(part, before)
        self.assertIn('Person 7', everybody)
        self.assertIn('Already there, not changed:\n\n  Ana Example  ana@example.com', everybody)
        self.assertTrue(text.rstrip().endswith('mlsk people apply'), text)
        self.assertEqual(len(people.load(self.root)['people']), 51)

    def test_cancel_and_nothing_new(self):
        before = people.path(self.root).read_text()
        self.assertIn('Nothing was changed.', self.run_import(self.many(), '3'))
        self.assertIn('Everybody in the file is on the list already.', self.run_import(f'name,email\nAna,{ANA["email"]}\n'))
        self.assertEqual(people.path(self.root).read_text(), before)

    def test_wrong_lines_change_nothing(self):
        before, said = people.path(self.root).read_text(), []

        def run():
            with self.assertRaises(SystemExit):
                command.import_file(str(self.root / 'people.csv'))
            said.append(True)
        (self.root / 'people.csv').write_text('name,email\nGood,good@example.com\n' + ''.join(f'Person {n},wrong{n}\n' for n in range(14)))
        text = self.menu(run=run)
        self.assertIn('✗ Nothing was imported. 14 lines need a correction:', text)
        self.assertIn('    Line 3   Person 0: wrong0 is not an email address', text)
        self.assertIn('    and 4 more', text)
        self.assertEqual(people.path(self.root).read_text(), before)


if __name__ == '__main__':
    unittest.main()
