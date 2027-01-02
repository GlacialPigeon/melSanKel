"""UrBackup: its files, the disk for the backups, the computers and the messages. With a real server and client: dev/experiments/p13 and p14."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import yaml
import backup_inventory
import catalogue
import cli.base as base
import cli.computer as command
import cli.extra as extra
import extras
import host_storage
import plugins
import urbackup_api
import watch
from _sample_config import sample_config

module = plugins.get('services', 'urbackup')
DAY = 86400


class Api:
    """What the real one does, in memory."""

    def __init__(self, items=(), **status):
        self.items, self.gone, self.changed, self.removed, self.state = [dict(item) for item in items], [], [], [], status

    def computers(self):
        return self.items

    def leaving(self):
        return self.gone

    def keep(self, number):
        self.items += [item for item in self.gone if item['id'] == number]
        self.gone = [item for item in self.gone if item['id'] != number]

    def call(self, _action, **_values):
        return self.state

    def add(self, name):
        if name in [item['name'] for item in self.gone]:
            return None
        self.items.append({'id': 9, 'name': name})
        return 9, 'key-1'

    def change_computer(self, number, **changes):
        self.changed.append((number, changes))

    def change_mail(self, **changes):
        self.mail = changes

    def change_settings(self, **changes):
        self.changed.append(changes)

    def remove(self, number):
        self.removed.append(number)


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(catalogue.configure, sample_config())
        self.root = Path(folder.name).resolve()
        self.disk = self.root / 'disk'
        self.disk.mkdir()
        self.render('server')
        for item in (patch.object(base, 'ROOT', self.root / 'stacks'), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.__enter__()
            self.addCleanup(item.__exit__, None, None, None)

    def render(self, place):
        shutil.rmtree(self.root / 'stacks', ignore_errors=True)
        (self.root / 'stacks').mkdir()
        config = {**sample_config(), 'extras': {'services': 'urbackup', 'urbackup_place': place}}
        catalogue.render(self.root / 'stacks', permissions=False, config=config)
        self.config = config
        return yaml.safe_load((self.root / 'stacks/urbackup/compose.yaml').read_text())['services']['app']

    def go(self, function, *arguments, typed=(), **options):
        out, typed, code, result = io.StringIO(), list(typed), None, None
        with patch('builtins.input', lambda _p='': typed.pop(0)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                result = function(*arguments, **options)
            except SystemExit as stop:
                code = stop.code
        self.assertEqual(typed, [], out.getvalue())
        return out.getvalue(), code, result

    def test_the_files(self):
        app = self.render('/mnt/backup')
        self.assertEqual(app['volumes'][1], {'type': 'bind', 'source': '/mnt/backup/melsankel-computers', 'target': '/backups', 'bind': {'create_host_path': False}},
                         'without the disk it does not start, so it cannot fill the disk of the server')
        self.assertEqual(sorted(app['ports']), sorted([f'{catalogue.HOST}:55415:55415', next(port for port in app['ports'] if port.startswith('127.0.0.1:'))]), 'the page only through the proxy')
        self.assertFalse({'URBACKUP_PASSWORD', 'URBACKUP_USER'} & set(app['environment']))
        self.assertFalse(hasattr(module, 'FROM_OUTSIDE'), 'never on the internet')

    def test_the_backups_stay_out_of_the_backup_and_of_a_restore(self):
        stacks = self.root / 'stacks'
        for name in (module.folder_of('server', stacks), stacks / 'urbackup/db'):
            name.mkdir(exist_ok=True)
        (module.folder_of('server', stacks) / 'big').write_text('x')
        file = self.root / 'config.toml'
        file.write_text('x')
        plan = backup_inventory.plan(stacks, [{'slug': 'urbackup'}], self.config, file, self.root / 'copies', inspect=False)
        self.assertEqual([item['source'] for item in plan['roots'] if item['kind'] == 'bind'], [str(stacks / 'urbackup')])
        self.assertNotIn(stacks / 'urbackup', module.folder_of('server', stacks).parents, 'a restore replaces the folder of the service')

    def test_the_place(self):
        for good in ('server', '/mnt/backup', '/media/usb'):
            self.assertIsNone(module.read_place(good)[1])
        for bad in ('', '/', '/mnt', '/etc/x', '/mnt/../etc', '/mnt/a:b', 'backup'):
            self.assertIsNotNone(module.read_place(bad)[1], bad)
        self.assertIsNone(extras.problem({'extras': {'services': 'urbackup', 'urbackup_place': 'server'}}))
        self.assertIsNotNone(extras.problem({'extras': {'services': 'urbackup'}}))

    def test_the_question(self):
        ready = [{'path': '/mnt/backup', 'total': 2 * 1024 ** 4, 'free': int(112.1 * 1024 ** 3)}]
        usage = lambda path: types.SimpleNamespace(total=500 * 1024 ** 3, free=180 * 1024 ** 3)
        asked = []
        with patch.object(host_storage, 'disks', lambda kinds: asked.append(kinds) or (ready, [])), patch('shutil.disk_usage', usage), patch.object(host_storage, '_chosen', ''):
            text, _, place = self.go(module.choose_place, typed=['1'])
            self.assertEqual(place, '/mnt/backup')
            self.assertIn('  Where should the backups of the computers go?\n  They need a lot of space, best on a disk of their own.\n'
                          '  Only disks connected to this server can be used, not a NAS or a network share.\n\n'
                          '  [1] /mnt/backup   2.0 TiB, 112.1 GiB free\n  [2] On the disk of this server, 180.0 GiB free\n', text)
            self.assertNotIn('If this disk fails', text)
            text, _, place = self.go(module.choose_place, typed=['2'])
        self.assertEqual(place, 'server')
        self.assertIn('  ! If this disk fails, the backups of the computers are gone too.\n', text)
        self.assertEqual(set(asked), {('ext4', 'xfs', 'btrfs')})
        # The data on a disk of its own: `server` would be that disk again, so it is there once.
        ready.append({'path': '/mnt/data', 'total': 30 * 1024 ** 3, 'free': 20 * 1024 ** 3})
        with patch.object(host_storage, 'disks', lambda _: (ready, [])), patch.object(host_storage, '_chosen', '/mnt/data'):
            text, _, place = self.go(module.choose_place, typed=['2'])
        self.assertEqual(place, '/mnt/data')
        self.assertNotIn('On the disk of this server', text)
        self.assertIn('  [2] /mnt/data     30.0 GiB, 20.0 GiB free\n      Your data is on this disk too. The backups of the computers can fill it.\n', text)
        self.assertEqual(module.disk_note({'urbackup_place': '/mnt/backup'})[0], '/mnt/backup')
        self.assertEqual(module.disk_note({'urbackup_place': 'server'})[0], '')

    def test_the_start(self):
        ran = []
        done = lambda args, **_: ran.append(args) or types.SimpleNamespace(returncode=0)
        with patch('subprocess.run', done):
            module.before_start()
            self.assertTrue((self.root / 'stacks/computer-backups').is_dir())
            self.assertEqual(len(ran), 1)
            self.assertNotIn(catalogue.read_env(self.root / 'stacks/urbackup/.env')['URBACKUP_PASSWORD'], ' '.join(ran[0]))
            (self.root / 'stacks/urbackup/db/backup_server_settings.db').write_text('x')
            module.before_start()
        self.assertEqual(len(ran), 1, 'the password is set once, before the first start')
        self.render('/mnt/backup')
        with patch('os.path.ismount', return_value=False):
            self.assertRaisesRegex(RuntimeError, 'is not connected: /mnt/backup', module.before_start)

    def test_a_new_server_has_no_folder_for_the_backups_yet(self):
        import cli.backup as cli_backup
        shutil.rmtree(self.root / 'stacks/computer-backups', ignore_errors=True)
        calls = []
        with patch.object(base, 'network'), patch.object(base, 'compose', lambda *args, **_: calls.append((args[:2], (self.root / 'stacks/computer-backups').is_dir()))), \
                patch.object(module.subprocess, 'run', lambda *_, **__: types.SimpleNamespace(returncode=0)):
            cli_backup.BackupHost().up(['urbackup'])
        self.assertEqual(calls, [(('urbackup', 'up'), True)], 'a restore starts it like mlsk start')

    def test_the_settings_once(self):
        api = Api()
        with patch.object(module, 'api', lambda _root: api):
            self.go(module.after_start)
            self.go(module.after_start)
        self.assertEqual(len(api.changed), 1)
        self.assertEqual((api.changed[0]['internet_server'], api.changed[0]['internet_image_backups']), ('urbackup.' + catalogue.DOMAIN, False))
        self.assertEqual(api.changed[0]['cleanup_window'], '1-7/3-7', 'longer than an hour after the backup of the server, which starts it again')

    def test_adding_a_computer(self):
        api = Api()
        with patch.object(module, 'api', lambda _root: api), patch.object(module, 'program_ready', lambda _root: True):
            text, code, _ = self.go(command.add, typed=['Reception/1', 'Reception'])
            self.assertIsNone(code, text)
            address = f'https://urbackup.{catalogue.DOMAIN}/x?a=download_client&clientid=9&authkey=key-1&os=windows'
            self.assertIn('  2. Open this address and install the program:\n\n     ' + address + '\n\n  3. The first backup starts by itself. It can take hours.\n', text)
            self.assertIn('✓ Reception can be backed up now On that computer: 1. If UrBackup is installed there already, uninstall it first. Otherwise it stays with its old server. 2. Open', ' '.join(text.split()))
            self.assertIn('The disk of this server has no room for the whole disk C.', ' '.join(text.split()))
            self.assertIn(f'not here or in the program on the computer: https://urbackup.{catalogue.DOMAIN}', ' '.join(text.split()))
            self.assertIn('Reception', module.listed(base.ROOT))
            with patch.object(base, 'read_env', lambda _path: {'BACKUP_PLACE': '/mnt/backup'}):
                self.assertIn('and once a week the whole disk C, so you can bring back Windows too.', ' '.join(self.go(command.add, 'Till')[0].split()))
            # Finding 134: a new link ends the connection of a computer that works, so it is asked first.
            before = len(api.changed)
            text, _, _ = self.go(command.add, 'reception', typed=['2'])
            self.assertIn('  Reception is on the list already, no backup yet.\n  With a new link the program that is on it now stops working.\n\n  [1] Make a new link\n  [2] Cancel\n', text)
            self.assertTrue(text.endswith('  Nothing was changed.\n') and len(api.changed) == before)
            text, _, _ = self.go(command.add, 'reception', typed=['1'])
            self.assertEqual(api.changed[-1][0], 9, 'once more with a new key')
            self.assertIn('authkey=' + api.changed[-1][1]['internet_authkey'], text)
            # One that was removed, with its backups kept, comes back without a question: its key does not work anyway.
            module.save_list(base.ROOT, {**module.listed(base.ROOT), 'Reception': {'added': 1, 'kept': True}})
            self.assertIn('can be backed up now', self.go(command.add, 'Reception')[0])
            self.assertNotIn('kept', module.listed(base.ROOT)['Reception'])
        with patch.object(module, 'api', lambda _root: api), patch.object(module, 'program_ready', lambda _root: False):
            self.assertEqual(self.go(command.add, 'Office')[1], 1)

    def test_a_computer_that_waits_to_be_deleted(self):
        """Finding 132: UrBackup deletes it during the night. Until then the name is taken, and the list does not show it."""
        api = Api()
        api.gone = [{'id': 4, 'name': 'OfficePC', 'lastbackup': 5}]
        with patch.object(module, 'api', lambda _root: api), patch.object(module, 'program_ready', lambda _root: True):
            text, code, _ = self.go(command.add, 'officepc', typed=['2'])
            self.assertEqual((code, len(api.gone), api.changed), (None, 1, []))
            self.assertIn('  OfficePC is being removed, its backups are deleted during the night.\n\n  [1] Keep it and its backups, and back it up again\n  [2] Cancel\n', text)
            text, code, _ = self.go(command.add, 'officepc', typed=['1'])
            self.assertEqual((code, api.gone, [item['name'] for item in api.items], api.changed[-1][0]), (None, [], ['OfficePC'], 4))
            self.assertIn('clientid=4&authkey=' + api.changed[-1][1]['internet_authkey'], text)
            with patch.object(api, 'add', lambda _name: None):
                text, code, _ = self.go(command.add, 'Other')
            self.assertEqual(code, 1)
            self.assertIn('UrBackup did not add Other', text)

    def test_the_list_and_removing(self):
        api = Api([{'id': 1, 'name': 'Reception', 'lastbackup': 0}, {'id': 2, 'name': 'Office-2', 'lastbackup': 0}])
        with patch.object(module, 'api', lambda _root: api), patch.object(command.time, 'time', lambda: 100 * DAY):
            api.items[0]['lastbackup'] = 100 * DAY - 3 * 3600
            text = self.go(command.show)[0]
            self.assertIn('  Office-2   no backup yet\n  Reception  last backup 3 h ago\n', text)
            self.assertIn('Does the program on a computer say "Unknown client"? It belongs to another server. Add the computer here and follow the steps.', ' '.join(text.split()))
            text = self.go(command.remove, 'reception', typed=['1'])[0]
            self.assertIn('  What happens to the backups of Reception?\n\n  [1] Keep them\n  [2] Delete them\n  [3] Cancel\n', text)
            self.assertEqual((api.removed, api.changed[0][0]), ([], 1))
            self.assertIn('removed, its backups are kept', self.go(command.show)[0])
            self.go(command.remove, 'Reception', typed=['3'])
            self.go(command.remove, 'Reception', typed=['2'])
        self.assertEqual((api.removed, module.listed(base.ROOT)), ([1], {}))
        with patch.object(module, 'api', lambda _root: api):
            self.assertEqual(self.go(command.remove, 'other')[1], 1)

    def test_the_messages(self):
        now = 100 * DAY
        api = Api([{'id': 1, 'name': 'Reception', 'lastbackup': now - 3 * DAY - 60}, {'id': 2, 'name': 'Office-2', 'lastbackup': 0}, {'id': 3, 'name': 'Laptop', 'lastbackup': 5, 'lastbackup_image': now - DAY},
                   {'id': 4, 'name': 'Old', 'lastbackup': 5}, {'id': 5, 'name': 'New', 'lastbackup': 0}])
        module.save_list(base.ROOT, {'Office-2': {'added': now - 4 * DAY}, 'Old': {'added': 1, 'kept': True}, 'New': {'added': now - DAY}})
        with patch.object(module, 'api', lambda _root: api):
            found = {reading.key: reading for reading in module.watch(base.ROOT, now, watch.Reading)}
            self.assertEqual({key: reading.state for key, reading in found.items()}, {'computer-1': 'warning', 'computer-2': 'warning', 'computer-3': 'ok', 'computer-5': 'ok'})
            self.assertEqual(found['computer-1'].text, 'Reception was last backed up 3 days ago.\nTurn it on and connect it to the network.')
            self.assertEqual(found['computer-2'].text, 'Office-2 was added 4 days ago and has no backup yet.\nInstall the program on it: mlsk computer add Office-2')
            api.state = {'nospc_stalled': True}
            self.assertEqual(module.watch(base.ROOT, now, watch.Reading)[0].state, 'critical')
        self.assertEqual(watch.TEXT['computers'][0], 'A computer has no new backup')

    def test_removing_it_with_the_backups(self):
        folder = module.folder_of('server', base.ROOT)
        folder.mkdir()
        self.assertEqual(module.kept_in(base.ROOT), folder)
        module.delete_data(base.ROOT)
        self.assertFalse(folder.exists())
        self.assertEqual(getattr(module, 'CHANGES_ONLY', False), False)
        self.assertTrue(extra)


class Client(unittest.TestCase):
    def test_the_sign_in(self):
        """The same steps as the page of UrBackup: the password itself is never sent."""
        seen = []

        def opener(request, timeout):
            action, values = request.full_url.split('?a=')[1], dict(urllib.parse.parse_qsl(request.data.decode()))
            seen.append((action, values))
            secret = hashlib.pbkdf2_hmac('sha256', hashlib.md5(b'saltsecret').digest(), b'salt', 10).hex()
            good = values.get('password') == hashlib.md5(('rnd' + secret).encode()).hexdigest()
            answer = {'salt': {'ses': 's1', 'salt': 'salt', 'rnd': 'rnd', 'pbkdf2_rounds': 10}, 'login': {'success': good},
                      'status': {'status': [{'id': 1, 'name': 'A', 'delete_pending': ''}, {'id': 2, 'name': 'B', 'delete_pending': '1'}]},
                      'settings': {'saved_ok': True} if values.get('sa') == 'general_save' else {'settings': {'one': {'value': True}, 'two': 'x', 'list': [1]}}}[action]
            return contextlib.nullcontext(types.SimpleNamespace(read=lambda: json.dumps(answer).encode()))
        api = urbackup_api.UrBackup(1, 'operator', 'secret', opener)
        self.assertEqual(([item['name'] for item in api.computers()], [item['name'] for item in api.leaving()]), (['A'], ['B']))
        api.keep(2)
        self.assertEqual({key: seen[-1][1].get(key) for key in ('remove_client', 'stop_remove_client')}, {'remove_client': '2', 'stop_remove_client': 'true'})
        self.assertNotIn('secret', json.dumps(seen))
        api.change_settings(two='y')
        self.assertEqual({key: seen[-1][1].get(key) for key in ('one', 'two', 'sa', 'ses', 'list')}, {'one': 'true', 'two': 'y', 'sa': 'general_save', 'ses': 's1', 'list': None})
        self.assertRaisesRegex(RuntimeError, 'does not accept the password', urbackup_api.UrBackup(1, 'operator', 'wrong', opener).login)


if __name__ == '__main__':
    unittest.main()
