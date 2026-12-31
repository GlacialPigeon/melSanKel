"""`mlsk handover`: one page for the person who gets the server, without a password."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_settings
import catalogue
import cli.base as base
import cli.handover as command
import people
import plugins
import setup_config
from _sample_config import sample_config


class Handover(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(catalogue.configure, sample_config())
        self.root = Path(folder.name)
        self.config = {**sample_config(domain='example.com'), 'domain': {'name': 'example.com', 'provider': 'cloudflare'}, 'extras': {'services': 'nextcloud,paperless,urbackup', 'paperless_languages': 'eng', 'urbackup_place': 'server'}}
        catalogue.render(self.root, permissions=False, config=self.config)
        for item in (patch.object(base, 'ROOT', self.root), patch.object(setup_config, 'load', lambda *_, **__: self.config),
                     patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8', 'TZ': 'UTC'})):
            item.start()
            self.addCleanup(item.stop)

    def page(self):
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen):
            command.show()
        self.assertTrue(all(len(line) <= 80 for line in screen.getvalue().splitlines()), screen.getvalue())
        return screen.getvalue()

    def test_everything(self):
        people.save(self.root, {'groups': {'accounting': {}}, 'people': [{'name': 'Ana Example', 'email': 'ana@example.com', 'roles': ['owner'], 'groups': []},
                                                                      {'name': 'Bor Example', 'email': 'bor@example.com', 'roles': ['user'], 'groups': ['accounting']}]})
        data = backup_settings.new_settings(local={'path': '/copies', 'mount': {}}, remotes=['sftp'])
        (self.root / '_lab/backup-settings.json').write_text(backup_settings.dump(data))
        (self.root / '_lab/backup-result.json').write_text(json.dumps({'last_success': {'local': 1800000000, 'sftp': 1700000000}}))
        with patch.object(plugins.get('backup_targets', 'sftp'), 'location', lambda _root: 'nas.example.com, folder /srv/melSanKel_backups/server_1a'):
            text = self.page()
        self.assertIn('HANDOVER\n────────\n\n  Addresses\n    Nextcloud    https://nextcloud.example.com\n    Paperless    https://paperless.example.com\n    Vaultwarden  https://vault.example.com\n\n'
                      '  People\n    Ana Example  owner\n    Bor Example  user, accounting\n\n  Backups\n    When          every day at 03:00\n    Local folder  /copies\n    SFTP server   nas.example.com, folder /srv/melSanKel_backups/server_1a\n    Last one      ', text)
        self.assertIn(', checked\n    Not included  the backups of the computers\n\n  Recovery key\n    Without it nobody can open the backups. Write down who has it:\n\n    ____', text)
        self.assertIn('    1. Install Debian 13 on a new device\n    2. Get melSanKel and start the restore:\n       git clone https://github.com/GlacialPigeon/melSanKel.git\n       cd melSanKel && bash install.sh restore\n    3. Enter the recovery key\n', text)
        self.assertIn('  The domain example.com has to be renewed every year at your provider.', text)
        for name in ('nextcloud', 'paperless', 'urbackup'):
            for key, value in catalogue.read_env(self.root / name / '.env').items():
                if 'PASS' in key or 'SECRET' in key:
                    self.assertNotIn(value, text)
        for name in ('pihole', 'npm.', 'urbackup.'):
            self.assertNotIn(name, text, 'no page for the administration')

    def test_without_people_backups_and_a_paid_domain(self):
        self.config = sample_config()
        catalogue.render(self.root / 'other', permissions=False, config=self.config)
        with patch.object(base, 'ROOT', self.root / 'other'):
            text = self.page()
        self.assertIn('There are none. When the server breaks, everything is lost.', text)
        for word in ('People', 'renewed', 'Recovery key', 'Nextcloud'):
            self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
