#!/usr/bin/env python3
"""A share is found by the Windows name of its computer, and followed when that computer gets another address."""
import configparser
import io
import json
import os
import socket
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import samba_name
from backup_targets import samba


def reply(ident, address=(192, 168, 1, 50), flags=0x8500, more=()):
    name = b'\x20' + b'A' * 32 + b'\0'
    return struct.pack('!HHHHHH', ident, flags, 0, 1, 0, 0) + name + struct.pack('!HHIH', 0x20, 1, 300, 6 + 6 * len(more)) + b''.join(b'\0\0' + bytes(item) for item in (address, *more))


class Name(unittest.TestCase):
    def test_the_ways_in_their_order(self):
        asked = []

        def system(host):
            asked.append(host)
            return {'nas': ['192.168.1.5'], 'mac.local': ['192.168.1.6']}.get(host, [])
        with patch.object(samba_name, '_system', system), patch.object(samba_name, '_netbios', lambda host: ['192.168.1.7'] if host == 'OFFICEPC' else []), \
                patch.object(samba_name, '_answers', lambda _: True):
            self.assertEqual([samba_name.find(host) for host in ('192.168.1.9', 'nas', 'mac', 'OFFICEPC', 'nobody', 'nas.example.org')],
                             ['192.168.1.9', '192.168.1.5', '192.168.1.6', '192.168.1.7', '', ''])
        self.assertNotIn('nas.example.org.local', asked)

    def test_the_question_and_the_answer(self):
        data = samba_name.question('OFFICEPC', 7)
        self.assertEqual(len(data), 50)
        decoded = bytes(((data[i] - 0x41) << 4) | (data[i + 1] - 0x41) for i in range(13, 45, 2))
        self.assertEqual(decoded, b'OFFICEPC       \x20')
        self.assertEqual(samba_name.answer(reply(7), 7), ['192.168.1.50'])
        for bad in (reply(8), reply(7, flags=0x8583), reply(7, address=(8, 8, 8, 8)), reply(7)[:40], b''):
            self.assertEqual(samba_name.answer(bad, 7), [])

    def test_a_card_without_a_connection_is_passed_over(self):
        """Found on the Raspberry Pi: the computer also gave the address of its network card that was not connected."""
        self.assertEqual(samba_name.answer(reply(7, address=(169, 254, 83, 107), more=((192, 168, 1, 20),)), 7), ['169.254.83.107', '192.168.1.20'])
        listening = {'192.168.1.20'}
        with patch.object(samba_name, '_answers', lambda address: address in listening):
            for system, netbios, wanted in ((['169.254.83.107'], ['192.168.1.20'], '192.168.1.20'),
                                            (['169.254.83.107', '192.168.1.20'], [], '192.168.1.20'),
                                            (['192.168.1.99'], ['169.254.83.107', '192.168.1.20'], '192.168.1.20'),
                                            (['192.168.1.99'], [], '192.168.1.99'),  # it is switched off, or shares nothing
                                            (['169.254.83.107'], [], '')):
                with patch.object(samba_name, '_system', lambda host: system if host == 'OFFICEPC' else []), patch.object(samba_name, '_netbios', lambda _: netbios):
                    self.assertEqual(samba_name.find('OFFICEPC'), wanted)

    def test_whether_a_file_server_answers(self):
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            server.listen()
            with patch.object(samba_name, 'PORT', server.getsockname()[1]):
                self.assertTrue(samba_name._answers('127.0.0.1'))
        with patch.object(samba_name, 'PORT', 1):
            self.assertFalse(samba_name._answers('127.0.0.1'))


class Share(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def host(self):
        config = configparser.ConfigParser(interpolation=None)
        config.read(self.root / '_lab/rclone.conf')
        return config['melsankel_samba']['host']

    def configure(self, share, address, user='me'):
        typed, out = iter((share, user, '')), io.StringIO()
        with patch.object(samba, 'ask', lambda *_, **__: next(typed)), patch.object(samba_name, 'find', lambda _: address), redirect_stdout(out):
            samba.configure(self.root)
        return ' '.join(out.getvalue().split())

    def test_the_last_entry_is_offered_again_without_the_password(self):
        asked = []

        def ask(what, *, default=None, **_):
            asked.append((what, default))
            return answers.pop(0) or default
        with patch.object(samba, 'ask', ask), patch.object(samba, '_call', lambda *_, **__: 'HIDDEN'), \
                patch.object(samba_name, 'find', lambda host: {'OFFICEPC': '192.168.1.50'}.get(host, host if host[0] == '1' else '')), \
                redirect_stdout(io.StringIO()):
            for typed, offered in (
                    (['\\\\OFFICEPC\\Backup', 'guest', 'wrong'], [('share, for example //192.168.1.10/backups', None), ('username', 'guest'), ('password', None)]),
                    ([None, 'OFFICE\\Admin', 'right'], [('share', '//OFFICEPC/Backup'), ('username', 'guest'), ('password', None)]),
                    (['//192.168.1.9/data/copies', None, 'right'], [('share', '//OFFICEPC/Backup'), ('username', 'OFFICE\\Admin'), ('password', None)]),
                    (['//GHOST/x', 'me', ''], [('share', '//192.168.1.9/data/copies'), ('username', 'OFFICE\\Admin'), ('password', None)]),
                    ([None, None, ''], [('share', '//GHOST/x'), ('username', 'me'), ('password', None)])):
                answers = list(typed)
                asked.clear()
                samba.configure(self.root)
                self.assertEqual(asked, offered)
            samba.forget(self.root)
            answers = ['//nas/x', 'me', '']
            asked.clear()
            samba.configure(self.root)
            self.assertEqual(asked[0], ('share, for example //192.168.1.10/backups', None), 'a removed destination offers nothing')

    def test_the_name_is_kept_and_the_address_used(self):
        text = self.configure('\\\\OFFICEPC\\Backup', '192.168.1.50')
        self.assertEqual(self.host(), '192.168.1.50')
        self.assertNotIn('not found', text)
        self.assertTrue(samba.location(self.root).startswith('//OFFICEPC/Backup/melSanKel_backups/'))

    def test_the_address_that_was_found_is_shown(self):
        import backup_configure
        manager = backup_configure.manager
        for share, note in (('//OFFICEPC/Backup', '\n\n  OFFICEPC is at 192.168.1.50. If the address changes, the server finds the\n  computer by its name.\n'), ('//192.168.1.50/Backup', '\n')):
            self.configure(share, '192.168.1.50')
            out = io.StringIO()
            with patch.object(manager, 'root', lambda: self.root), patch.object(manager, 'test_remote', lambda *_: None), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'}), redirect_stdout(out):
                backup_configure.connect('samba', lambda: 'key')
            self.assertTrue(out.getvalue().endswith('The Samba share works' + note), out.getvalue())

    def test_the_folder_of_the_backups_is_not_made_twice(self):
        places = set()
        for share in ('//192.168.1.9/Backup', '//192.168.1.9/Backup\\melSanKel_backups', '//192.168.1.9/Backup/melSanKel_backups/',
                      '//192.168.1.9/Backup/melSanKel_backups/homeserver_3f9a1c07'):
            self.configure(share, '192.168.1.9')
            places.add(samba.remote_path(self.root))
        self.assertEqual(len(places), 1, places)
        self.assertRegex(places.pop(), r'^melsankel_samba:Backup/melSanKel_backups/[a-z0-9-]+_[0-9a-f]{8}$')
        self.configure('//192.168.1.9/Backup/office/my_melSanKel_backups', '192.168.1.9')
        self.assertIn('Backup/office/my_melSanKel_backups/melSanKel_backups/', samba.remote_path(self.root))

    def test_a_windows_domain_stands_in_front_of_the_name(self):
        for typed, expected in (('me', ('WORKGROUP', 'me')), ('OFFICE\\me', ('OFFICE', 'me')), ('guest', ('WORKGROUP', 'guest'))):
            self.configure('//192.168.1.9/backup', '192.168.1.9', user=typed)
            config = configparser.ConfigParser(interpolation=None)
            config.read(self.root / '_lab/rclone.conf')
            self.assertEqual((config['melsankel_samba']['domain'], config['melsankel_samba']['user']), expected)

    def test_a_new_address_is_followed(self):
        self.configure('//OFFICEPC/Backup', '192.168.1.50')
        before = os.stat(self.root / '_lab/rclone.conf').st_mode & 0o777
        with patch.object(samba_name, 'find', lambda _: '192.168.1.77'):
            samba.refresh(self.root)
        self.assertEqual(self.host(), '192.168.1.77')
        self.assertEqual(os.stat(self.root / '_lab/rclone.conf').st_mode & 0o777, before)
        with patch.object(samba_name, 'find', lambda _: ''):  # the computer is off: the last address stays
            samba.refresh(self.root)
        self.assertEqual(self.host(), '192.168.1.77')

    def test_an_address_and_an_unknown_name(self):
        self.configure('//192.168.1.9/backup', '192.168.1.9')
        self.assertNotIn('samba_name', json.loads((self.root / '_lab/backup-targets.json').read_text()))
        with patch.object(samba_name, 'find', side_effect=AssertionError('nothing to look up')):
            samba.refresh(self.root)
        self.assertIn('was not found on this network', self.configure('//GHOST/x', ''))
        self.assertEqual(self.host(), 'GHOST')


if __name__ == '__main__':
    unittest.main()
