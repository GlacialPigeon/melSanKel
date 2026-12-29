"""The backup destination SFTP: the fingerprint, the key and the sentences. With real servers: dev/experiments/p9_sftp.sh."""
import configparser
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import backup_inventory
import plugins
import rclone_config

sftp = plugins.get('backup_targets', 'sftp')
FOUND = [('[nas.example.com]:2222 ssh-ed25519 AAAA', 'SHA256:one', 'ED25519')]


class Setup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / '_lab').mkdir()
        self.keys = 0

    def new_key(self):
        self.keys += 1
        return f'-----BEGIN KEY-----\nSECRET{self.keys}\n-----END KEY-----\n', f'ssh-ed25519 PUBLIC{self.keys} melSanKel'

    def go(self, *typed, choices=(), answers=(), found=FOUND):
        """`answers`: what rclone says at each check, '' when it works."""
        typed, choices, answers, screen = list(typed), list(choices), list(answers), io.StringIO()

        def run(_argv, **_options):
            said = answers.pop(0)
            return types.SimpleNamespace(returncode=1 if said else 0, stdout='', stderr=said)
        with patch('builtins.input', lambda _p='': (typed if typed else choices).pop(0)), patch.object(sftp, 'scan', lambda host, port: found), patch.object(sftp, 'new_key', self.new_key), \
                patch.object(rclone_config.subprocess, 'run', run), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(screen):
            try:
                sftp.configure(self.root)
                error = ''
            except RuntimeError as problem:
                error = str(problem)
        self.assertEqual((typed, choices, answers), ([], [], []))
        self.assertNotIn('SECRET', screen.getvalue())
        return screen.getvalue(), error

    NEW = ('nas.example.com', '2222', 'backup', '/volume1/backups')

    def test_the_guided_setup(self):
        text, error = self.go(*self.NEW, choices=['1', '1', '1'], answers=['ssh: handshake failed: ssh: unable to authenticate', ''])
        self.assertEqual(error, '')
        self.assertIn('  The other device shows this fingerprint:\n\n    SHA256:one\n\n  Compare it with the one on that device.\n\n  [1] It is the same\n  [2] Cancel\n', text)
        self.assertIn('  Allow this key on the other device, for the user backup:\n\n    ssh-ed25519 PUBLIC1 melSanKel\n\n  [1] Done, check it\n  [2] Cancel\n', text)
        self.assertIn('✗ The other device does not accept the key yet', text)
        config = configparser.ConfigParser(interpolation=None)
        config.read(rclone_config.config_path(self.root))
        section = config['melsankel_sftp']
        self.assertEqual((section['host'], section['port'], section['user'], section['shell_type']), ('nas.example.com', '2222', 'backup', 'none'))
        self.assertEqual(section['key_pem'], '-----BEGIN KEY-----\\nSECRET1\\n-----END KEY-----\\n', 'one line, as rclone wants it')
        known = Path(section['known_hosts_file'])
        self.assertEqual((known.read_text(), oct(known.stat().st_mode & 0o777)), (FOUND[0][0] + '\n', '0o600'))
        self.assertIn(known.name, backup_inventory.CONTROL_FILES, 'a restored server still knows the other device')
        self.assertRegex(sftp.remote_path(self.root), r'^melsankel_sftp:/volume1/backups/melSanKel_backups/[a-z0-9-]+_[0-9a-f]{8}$')
        self.assertIn('nas.example.com, folder /volume1/backups/', sftp.location(self.root))

    def test_again_with_the_same_key(self):
        self.go(*self.NEW, choices=['1', '1'], answers=[''])
        text, _ = self.go('', '', '', '', choices=['1', '1'], answers=[''])
        self.assertIn('PUBLIC1', text, 'the other device allows it already')
        sftp.forget(self.root)
        self.assertEqual(json.loads((self.root / '_lab/backup-targets.json').read_text()).keys(), {'folder'}, 'only the name of the folder stays')
        self.assertFalse((self.root / '_lab' / sftp.KNOWN).exists())

    def test_the_folder_of_the_backups_is_not_made_twice(self):
        for typed, wanted in (('/volume1/backups/melSanKel_backups', '/volume1/backups/melSanKel_backups/'), ('/volume1/backups/melSanKel_backups/', '/volume1/backups/melSanKel_backups/'),
                              ('/melSanKel_backups', '/melSanKel_backups/'), ('melSanKel_backups', './melSanKel_backups/')):
            self.go(*self.NEW[:3], typed, choices=['1', '1'], answers=[''])
            self.assertRegex(sftp.remote_path(self.root), '^melsankel_sftp:' + wanted.replace('.', r'\.') + '[a-z0-9-]+_[0-9a-f]{8}$')
            self.assertEqual(self.go('', '', '', '', choices=['1', '1'], answers=[''])[1], '', 'what was saved is accepted again')

    def test_another_fingerprint_stops_before_the_key_is_shown(self):
        text, error = self.go(*self.NEW, choices=['2'])
        self.assertEqual(error, 'The connection was not set up')
        self.assertNotIn('ssh-ed25519', text)
        self.assertEqual(rclone_config.section(self.root, 'melsankel_sftp'), {})

    def test_every_key_that_is_trusted_is_shown(self):
        text, _ = self.go(*self.NEW, choices=['1', '1'], answers=[''], found=[*FOUND, ('x ssh-rsa BBBB', 'SHA256:two', 'RSA')])
        self.assertIn('  The other device shows these fingerprints:\n\n    SHA256:one (ED25519)\n    SHA256:two (RSA)\n', text)

    def test_what_is_typed(self):
        for check, good, bad in ((sftp._name, ('nas', '192.0.2.5', 'nas.example.com'), ('-oProxyCommand=x', 'a b', 'user@nas', 'nas/x')), (sftp._number, ('22', '65535'), ('0', '65536', 'x', '')),
                                 (sftp._folder, ('/volume1/backups', 'backups'), ('../x', 'a/../b', '/', 'a\nb', 'a:b'))):
            self.assertEqual([check(value) for value in good], [None] * len(good))
            for value in bad:
                self.assertIsNotNone(check(value), value)

    def test_the_sentences(self):
        for said, wanted in (('ssh: handshake failed: knownhosts: key mismatch', sftp.CHANGED), ('sftp: permission denied', 'The folder cannot be written to'),
                             ('ssh: handshake failed: read tcp 1->2: read: connection reset by peer', 'The other device does not accept the key yet'),
                             ('dial tcp: i/o timeout', 'the computer nas does not answer')):
            self.assertTrue(rclone_config.reason(said, 'nas', rclone_config.reasons_of('melsankel_sftp:x')).startswith(wanted), said)
        self.assertTrue(rclone_config.reason('permission denied', 'pc', rclone_config.reasons_of('melsankel_samba:x')).startswith('this user may not write'))


if __name__ == '__main__':
    unittest.main()
