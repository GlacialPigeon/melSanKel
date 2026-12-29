#!/usr/bin/env python3
"""A2: `mlsk status`, the state of the server on one page, and the same as data (docs/status.md). Offline."""
import contextlib
import datetime
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import backup_settings
import cli.base as base
import cli.main as cli_main
import cli.services as services
import final_summary
import watch
import wud_api

GIB = 1024 ** 3
AT = datetime.datetime(2026, 12, 28, 3, 0).timestamp()
APPS = [{'slug': slug, 'name': name, 'always': True, 'url': '', 'deployment': 'deployed'} for slug, name in
        (('vaultwarden', 'Vaultwarden'), ('paperless', 'Paperless'), ('wud', "What's Up Docker"))]
UTF8 = {'LC_ALL': 'C.UTF-8', 'COLUMNS': '100', 'NO_COLOR': '1'}


class Status(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / '_lab').mkdir()
        self.write('apps.json', APPS)
        self.states = {app['slug']: 'RUNNING' for app in APPS}
        self.updates = [{}, {}]
        self.usage = {'dev': 1, 'used_pct': 71.0, 'free': int(28.3 * GIB), 'inode_pct': 5.0}
        today = datetime.date.today().toordinal()
        self.state = {**watch.new_state(), 'last_run': time.time() - 60, 'trackers': {'space-system': {'days': [[today - 3 + day, int((40.3 - 4 * day) * GIB)] for day in range(4)]}}}
        self.backup()

    def write(self, name, data):
        (self.root / '_lab' / name).write_text(json.dumps(data))

    def backup(self, targets=(('local', 'VERIFIED'), ('samba', 'VERIFIED')), last=(('local', AT), ('samba', AT)), **more):
        self.chosen = [name for name, _ in targets]
        self.write('backup-result.json', {'time': AT, 'targets': dict(targets), 'last_success': dict(last), **more})
        self.write('backup-verify.json', {'time': AT - 86400, 'results': {name: ['ok', ''] for name, _ in targets}})
        self.write('backup-test.json', {'time': AT - 14 * 86400})

    def run_command(self, *options, env=UTF8):
        self.write('watch-state.json', self.state)
        out = io.StringIO()
        updates = {'side_effect': self.updates} if isinstance(self.updates, Exception) else {'return_value': self.updates}
        with contextlib.ExitStack() as stack:
            for patched in (patch.object(sys, 'argv', ['mlsk', 'status', *options]), patch.object(base, 'apply_runtime'), patch.object(base, 'ROOT', self.root),
                            patch.object(base, 'apps', return_value=APPS), patch.object(watch, 'load_state', return_value=self.state),
                            patch.object(watch.Host, 'fs', lambda host, path: self.usage if path == '/' or self.usage.get('one', True) else {**self.usage, 'dev': 2}),
                            patch.object(final_summary, 'service_states', return_value=self.states), patch.object(services, 'update_items', **updates),
                            patch.object(backup_settings, 'load', return_value={}), patch.object(backup_settings, 'selected', side_effect=lambda _: self.chosen),
                            patch.object(cli_main, 'needs_docker_access', create=True, return_value=False), patch.dict(os.environ, env), contextlib.redirect_stdout(out)):
                stack.enter_context(patched)
            cli_main.main()
        return out.getvalue()

    def rows(self, text):
        return [' '.join(line.split()) for line in text.splitlines() if line.strip()]

    def test_the_page(self):
        self.assertEqual(self.run_command(), '''
STATUS
──────

  Services  All 3 are running
  Disk      71% full, 28.3 GiB free, full in about 7 days
  Backup    made            2026-12-28 03:00, local folder and Samba share
            checked         2026-12-27
            opened as test  2026-12-14
  Updates   2 are available: mlsk updates

  ✓ All checks are fine
''')

    def test_a_disk_of_its_own_for_the_backups(self):
        places = [('system', '/', '/'), ('backup', '/mnt/server-backup/x', '/mnt/server-backup')]
        with patch.object(watch, 'places', lambda _host: places):
            text = self.run_command()
            self.assertIn('  System disk  71% full, 28.3 GiB free, full in about 7 days\n  Backup disk  71% full, 28.3 GiB free\n', text)

    def test_what_is_wrong_comes_below(self):
        self.states['paperless'] = 'STOPPED'
        self.state['checks'] = {'certificate': {'state': 'warning', 'since': AT, 'detail': 'It ends in 12 days.\nLook at: mlsk repair proxy'}}
        text = ' '.join(self.run_command().split())
        self.assertIn('Services 2 of 3 are running', text)
        self.assertIn('! Paperless is not running. Look at: mlsk logs paperless', text)
        self.assertIn(watch.TEXT['certificate'][0] + '. It ends in 12 days. Look at: mlsk repair proxy', text)
        self.assertNotIn('All checks are fine', text)

    def test_the_backup(self):
        said = lambda: ' '.join(self.run_command().split()).split('Backup ', 1)[1].split(' Updates')[0]
        self.backup(targets=(('local', 'VERIFIED'), ('samba', 'FAILED')), last=(('local', AT), ('samba', AT - 86400)), left_out={'paperless': 'its disk is missing.'})
        self.assertEqual(said(), 'made 2026-12-28 03:00, local folder not copied to the Samba share, last time 2026-12-27 03:00 without Paperless, its disk is missing '
                                 'checked 2026-12-27 opened as test 2026-12-14')
        self.write('backup-verify.json', {'time': AT, 'results': {'local': ['critical', 'x']}})
        self.assertIn('checked 2026-12-28, not everything was whole', said())
        for name in ('backup-verify.json', 'backup-test.json'):
            (self.root / '_lab' / name).unlink()
        self.assertIn('checked not yet, it runs by itself opened as test never: sudo mlsk backup test', said())
        (self.root / '_lab/backup-result.json').unlink()
        self.assertEqual(said(), 'none yet: sudo mlsk backup now')
        self.chosen = []
        self.assertEqual(said(), 'not set up: mlsk backup configure')

    def test_the_checks_do_not_run(self):
        self.state['last_run'] = time.time() - 7200
        with patch.object(watch, 'waits_after_boot', return_value=False):
            text = ' '.join(self.run_command().split())
        self.assertIn('! The checks of the server do not run. Look at: mlsk doctor', text)
        self.state['last_run'] = None
        self.assertIn('They start ten minutes after the installation', ' '.join(self.run_command().split()))

    def test_updates(self):
        for found, words in (([], 'Updates none'), ([{}], 'Updates 1 is available: mlsk updates'),
                             (wud_api.WudError('no'), "Updates not known, What's Up Docker does not answer")):
            self.updates = found
            self.assertIn(words, ' '.join(self.run_command().split()))

    def test_two_disks(self):
        self.usage['one'] = False
        rows = self.rows(self.run_command())
        self.assertIn('System disk 71% full, 28.3 GiB free, full in about 7 days', rows)
        self.assertIn('Data disk 71% full, 28.3 GiB free', rows)

    def test_narrow_and_without_utf8(self):
        self.states['paperless'] = 'UNHEALTHY'
        for width in (80, 60):
            text = self.run_command(env={**UTF8, 'COLUMNS': str(width)})
            self.assertTrue(all(len(line) <= width for line in text.splitlines()), text)

    def test_data(self):
        self.states['paperless'] = 'NOT READY'
        self.state['checks'] = {'certificate': {'state': 'warning', 'since': AT, 'detail': 'for example.com'}, 'apps': {'state': 'warning', 'since': AT, 'detail': 'x'}}
        text = self.run_command('--json')
        found = json.loads(text)
        self.assertEqual(found['services'][1], {'id': 'paperless', 'state': 'starting'})
        self.assertEqual(found['disks'], [{'id': 'system', 'used_percent': 71, 'free_bytes': int(28.3 * GIB), 'full_in_days': 7}])
        self.assertEqual([alert['id'] for alert in found['alerts']], ['certificate'])
        self.assertEqual(found['updates'], 2)
        self.assertEqual(found['backup']['destinations'][1], {'id': 'samba', 'made': found['backup']['made'], 'result': 'done'})
        self.assertTrue(all(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', value) for value in (found['time'], found['backup']['made'], found['backup']['opened'])))
        self.assertNotIn('example.com', text)
        self.assertNotIn(str(self.root), text)
        described = json.loads(re.search(r'```json\n(.*?)```', (ROOT / 'docs/status.md').read_text(), re.S).group(1))
        shape = lambda value: {key: shape(part) for key, part in value.items()} if isinstance(value, dict) else [shape(value[0])] if isinstance(value, list) and value else type(value).__name__
        self.assertEqual({**shape(found), 'time': '', 'backup': {**shape(found['backup']), 'left_out': ''}}, {**shape(described), 'time': '', 'backup': {**shape(described['backup']), 'left_out': ''}})

    def test_data_of_a_server_without_anything(self):
        self.chosen, self.updates = [], wud_api.WudError('no')
        for name in ('backup-result.json', 'backup-verify.json', 'backup-test.json'):
            (self.root / '_lab' / name).unlink()
        self.state = watch.new_state()
        found = json.loads(self.run_command('--json'))
        self.assertEqual(found['backup'], {'made': None, 'checked': None, 'whole': None, 'opened': None, 'destinations': [], 'left_out': []})
        self.assertIsNone(found['updates'])
        self.assertIsNone(found['disks'][0]['full_in_days'])


if __name__ == '__main__':
    unittest.main()
