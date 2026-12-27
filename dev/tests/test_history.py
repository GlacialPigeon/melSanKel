"""The two histories: who changed what and when, for people and for a web page. Kept for good, also through a restore."""
import ast
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import backup_configure
import backup_inventory
import backup_restore
import backup_settings
import cli.base as base
import cli.history as command
import cli.services as services
import history
import history_events
import history_versions
import people
import telegram_bot
import watch_settings

ANA = {'id': 'p-1', 'name': 'Ana Example', 'email': 'ana@example.com', 'roles': ['owner'], 'groups': []}
BOR = {'id': 'p-2', 'name': 'Bor Example', 'email': 'bor@example.com', 'roles': ['user'], 'groups': ['accounting']}


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / '_lab').mkdir()
        (self.root / '_lab/apps.json').write_text(json.dumps([{'slug': 'vaultwarden', 'name': 'Vaultwarden'}, {'slug': 'nextcloud', 'name': 'Nextcloud'}]))
        self.environment = {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8', 'TZ': 'UTC'}
        for item in (patch.object(base, 'ROOT', self.root), patch.object(base, 'DOMAIN', 'example.com'), patch.dict(os.environ, self.environment),
                     patch.object(history, 'actor', lambda: {'type': 'person', 'name': 'mia'})):
            item.start()
            self.addCleanup(item.stop)

    def texts(self, journal=history.CHANGES):
        return [(item['subject']['name'], item['text']) if journal == history.PEOPLE else item['text'] for item in history.load(self.root, journal)]

    def screen(self, action, *values, **named):
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen):
            action(*values, **named)
        return screen.getvalue()

    def write(self, journal, *lines):
        """(time, id of the entry, the rest)"""
        (self.root / history.FILES[journal]).write_text(''.join(json.dumps(line) + '\n' for line in lines))


class Entries(Case):
    def test_nothing_before_the_installation_is_complete_and_that_only_once(self):
        history.add('mail.on')
        self.assertEqual(self.texts(), [])
        history.installed(self.root, '0.9.0')
        history.installed(self.root, '0.9.0')
        history.add('mail.on')
        self.assertEqual(self.texts(), ['melSanKel was installed', 'Mail to the people on the list was turned on'])
        for journal in history.FILES:
            self.assertIn(Path(history.FILES[journal]).name, backup_inventory.CONTROL_FILES)
        self.assertEqual((self.root / history.FILES[history.CHANGES]).stat().st_mode & 0o777, 0o600)

    def test_the_form_for_a_web_page(self):
        history.installed(self.root, '0.9.0')
        history.add('service.updated', id='vaultwarden', name='Vaultwarden\n<b>', before='1.37.5', to='1.38.0', part='')
        data = json.loads(self.screen(command.show_changes, as_json=True))
        self.assertEqual((data['version'], data['server']['domain'], data['journal'], len(data['entries'])), (1, 'example.com', 'changes', 2))
        entry = data['entries'][1]
        self.assertRegex(entry['time'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual({key: entry[key] for key in entry if key not in ('time', 'id')}, {
            'version': 1, 'event': 'service.updated', 'actor': {'type': 'person', 'name': 'mia'}, 'subject': {'type': 'service', 'id': 'vaultwarden', 'name': 'Vaultwarden <b>'},
            'data': {'before': '1.37.5', 'to': '1.38.0', 'part': ''}, 'result': 'done', 'text': 'Vaultwarden <b> was updated to 1.38.0'})
        self.assertEqual(set(re.findall(r'^\| `(\w+)` \|', (ROOT / 'docs/history.md').read_text(), re.M)), set(entry) - {'version'})

    def test_every_event_is_used_and_described_and_every_call_is_known(self):
        used = set()
        for file in (ROOT / 'src').rglob('*.py'):
            if file.name == 'history_events.py':
                continue
            for node in ast.walk(ast.parse(file.read_text())):
                if isinstance(node, ast.Constant) and node.value in history_events.EVENTS:
                    used.add(node.value)
                if isinstance(node, ast.Call) and ast.unparse(node.func) == 'history.add' and isinstance(node.args[0], ast.Constant):
                    self.assertIn(node.args[0].value, history_events.EVENTS, file.name)
        used |= {'person.roles', 'person.groups'}  # put together in history_people.py
        self.assertEqual(set(history_events.EVENTS) - used, set())
        described = set(re.findall(r'`([a-z]+\.[a-z_]+)`', (ROOT / 'docs/history.md').read_text()))
        self.assertEqual(described - {'actor.name', 'subject.name'}, set(history_events.EVENTS))

    def test_who_it_was(self):
        with patch.object(history, 'actor', history_actor):
            with patch.dict(os.environ, {'SUDO_USER': 'mia'}), patch.object(history.os, 'geteuid', lambda: 0):
                self.assertEqual(history.actor(), {'type': 'person', 'name': 'mia'})
                with patch.dict(os.environ, {history.ACTOR: 'Telegram'}):
                    self.assertEqual(history.actor(), {'type': 'program', 'name': 'Telegram'})
            clean = {key: value for key, value in os.environ.items() if key not in ('SUDO_USER', 'SSH_CONNECTION')}
            with patch.dict(os.environ, clean, clear=True), patch.object(history.os, 'geteuid', lambda: 0), patch.object(history.sys, 'stdin', None):
                self.assertEqual(history.actor(), {'type': 'server', 'name': 'server'})

    def test_a_damaged_line_and_a_full_disk(self):
        history.installed(self.root, '0.9.0')
        with (self.root / history.FILES[history.CHANGES]).open('a') as stream:
            stream.write('{"id": "cut\n[1]\n')
        history.add('mail.off')
        self.assertEqual(len(self.texts()), 2)
        said = io.StringIO()
        with patch.object(history, '_write', side_effect=OSError(28, 'No space left on device')), contextlib.redirect_stderr(said):
            history.add('mail.on')
        self.assertIn('This change is not in the history, it could not be written: No space left on device', ' '.join(said.getvalue().split()))

    def test_the_screen(self):
        for minute in range(25):
            history.add('server.updated', to=f'1.0.{minute}', before='')
        text = self.screen(command.show_changes)
        self.assertTrue(text.startswith('\nCHANGES ON THIS SERVER\n──────────────────────\n\n  2'), text)
        self.assertEqual(text.count('mia  melSanKel was updated'), 20)
        self.assertTrue(text.endswith('1.0.24\n\n  Everything: mlsk history --all\n'), text)
        self.assertEqual(self.screen(command.show_changes, True).count('was updated'), 25)
        self.assertIn('There is nothing yet.', self.screen(command.show_people))

    def test_a_narrow_terminal(self):
        people.save(self.root, {'groups': {'accounting': {}, 'management': {}}, 'people': [{**ANA, 'roles': ['user', 'it', 'owner'], 'groups': ['accounting', 'management']}]})
        for width in (80, 60, 40):
            with patch.dict(os.environ, {'COLUMNS': str(width)}):
                text = self.screen(command.show_people)
            self.assertTrue(all(len(line) <= width for line in text.splitlines()), text)
            self.assertIn('management', text)


history_actor = history.actor


class People(Case):
    def test_the_list(self):
        people.save(self.root, {'groups': {'accounting': {}}, 'people': [ANA, BOR]})
        people.save(self.root, {'groups': {'accounting': {'files': 'view'}, 'sales': {}}, 'people': [ANA, {**BOR, 'name': 'Boris Example', 'email': 'boris@example.com', 'roles': ['it'], 'groups': []}]})
        people.save(self.root, {'groups': {'accounting': {'files': 'view'}}, 'people': [ANA]})
        people.save(self.root, {'groups': {'accounting': {'files': 'view'}}, 'people': [ANA]})
        self.assertEqual(self.texts(history.PEOPLE), [
            ('accounting', 'group added'), ('Ana Example', 'added to the list: owner'), ('Bor Example', 'added to the list: user, accounting'),
            ('accounting', 'group changed: files (only look)'), ('sales', 'group added'), ('Boris Example', 'new name, before it was Bor Example'),
            ('Boris Example', 'new email address'), ('Boris Example', 'new roles: it'), ('Boris Example', 'new groups: none'),
            ('sales', 'group removed'), ('Boris Example', 'taken off the list')])
        self.assertNotIn('@', (self.root / history.FILES[history.PEOPLE]).read_text(), 'no address in the history')
        text = self.screen(command.show_people, 'bor example')
        self.assertRegex(text, r'\n  \d{4}-\d\d-\d\d \d\d:\d\d  Bor Example    added to the list: user, accounting  mia\n')
        self.assertIn('Boris Example  taken off the list', text)
        self.assertNotIn('Ana', text)

    def test_the_same_person_with_a_new_id(self):
        people.save(self.root, {'groups': {}, 'people': [ANA]})
        people.save(self.root, {'groups': {}, 'people': [{**ANA, 'id': 'p-9'}]})
        self.assertEqual(len(self.texts(history.PEOPLE)), 1)

    def test_a_restore_keeps_what_happened_since(self):
        """The control files are replaced like in a real restore; an undo of it brings back exactly what was there."""
        for journal, name in history.FILES.items():
            entry = lambda number: {'id': str(number), 'time': f'2026-01-0{number}T00:00:00Z', 'actor': {}, 'subject': {}, 'text': str(number)}
            self.write(journal, entry(1), entry(3))
            content = self.root / 'content'
            (content / '_lab').mkdir(parents=True, exist_ok=True)
            (content / name).write_text(''.join(json.dumps(entry(number)) + '\n' for number in (1, 2)))
            stat = (content / name).stat()
            meta = {'type': 'file', 'uid': stat.st_uid, 'gid': stat.st_gid, 'mode': 0o600, 'mtime_ns': stat.st_mtime_ns}
            manifest = {'inventory': {'apps': [], 'roots': [{'archive': name, 'source': str(self.root / name), 'kind': 'control'}]}, 'files': {name: meta}}
            moved = backup_restore.replace_data(manifest, content, self.root, self.root / ('previous-' + journal))
            self.assertEqual([item['text'] for item in history.load(self.root, journal)], ['1', '2', '3'])
            self.assertEqual((self.root / name).stat().st_mode & 0o777, 0o600)
            backup_restore.undo(moved)
            self.assertEqual([item['text'] for item in history.load(self.root, journal)], ['1', '3'])


class Changes(Case):
    def setUp(self):
        super().setUp()
        history.installed(self.root, '0.9.0')

    def test_the_saved_settings(self):
        local = {'path': '/copies', 'mount': {'target': '/'}}
        settings = self.root / '_lab/backup-settings.json'
        load = lambda: backup_settings.load(settings)
        with patch.object(backup_configure.manager, 'settings_path', lambda: settings), patch.object(backup_configure.manager, 'settings', load), \
                patch.object(backup_configure.manager, 'root', lambda: self.root), patch('backup_timer.write_monitor'):
            data = backup_settings.new_settings(local=local)
            backup_configure.save(data)
            data = load()
            backup_configure.add_remote(data, 'sftp')
            backup_configure.save(data)
            data = load()
            data['schedule'], data['retain']['local'] = {'every': 'day', 'time': '04:00'}, 1
            backup_configure.save(data)
            data = load()
            data['remotes'] = []
            for part in ('retain', 'limits'):
                data[part].pop('sftp')
            backup_configure.save(data)
        watch_settings.save(self.root, {**watch_settings.load(self.root), 'disk.warning': 85})
        telegram_bot.save_settings(self.root, {'enabled': True, 'actions': False, 'danger': False})
        label = backup_settings.LABELS
        self.assertEqual(self.texts()[1:], [f"Backup destination added: {label['local']}", f"Backup destination added: {label['sftp']}", f"{label['local']} keeps 1 backup, no size limit",
                                            'Backups are made every day at 04:00', f"Backup destination removed: {label['sftp']}",
                                            f"Setting disk.warning: 85, before {watch_settings.SETTINGS['disk.warning'][0]}", 'The Telegram bot was turned on'])

    def look(self, *rows, **more):
        history_versions.look(self.root, containers={name: (project, image, identifier) for name, project, image, identifier in rows}, **more)

    def test_updates_whoever_made_them(self):
        vault = ('mlsk-vaultwarden', 'mlsk-vaultwarden')
        self.look((*vault, 'vaultwarden/server:1.37.5@sha256:a', 'one'), ('mlsk-nextcloud', 'mlsk-nextcloud', 'nextcloud:35', 'c'), ('mlsk-nextcloud-db', 'mlsk-nextcloud', 'postgres:18.1', 'd'),
                  ('foreign', 'other', 'x:1', 'x'))
        self.look((*vault, 'vaultwarden/server:1.37.5@sha256:a', 'one'))
        self.assertEqual(len(self.texts()), 1, 'nothing is new')
        history_versions.started(self.root, 'vaultwarden')
        self.look((*vault, 'vaultwarden/server:1.38.0', 'two'), ('mlsk-nextcloud', 'mlsk-nextcloud', 'nextcloud:35', 'new'), ('mlsk-nextcloud-db', 'mlsk-nextcloud', 'postgres:18.2', 'e'), ('foreign', 'other', 'x:2', 'y'))
        self.look((*vault, 'vaultwarden/server:latest', 'three'), only='vaultwarden')
        found = [(item['text'], item['actor']['name']) for item in history.load(self.root, history.CHANGES)][1:]
        self.assertEqual(sorted(found), [('Nextcloud (mlsk-nextcloud-db) was updated to 18.2', "What's Up Docker"), ('Nextcloud was updated, the version is still 35', "What's Up Docker"),
                                         ('Vaultwarden was updated', 'mia'), ('Vaultwarden was updated to 1.38.0', 'mia')])
        self.look((*vault, 'vaultwarden/server:1.37.5', 'one'), tell=False)
        self.look((*vault, 'vaultwarden/server:1.37.5', 'one'))
        self.assertEqual(len(self.texts()), 5, 'an older version after a restore is no update')

    def test_docker_that_does_not_answer(self):
        with patch.object(history_versions.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stdout='')):
            history_versions.look_quietly(self.root)
        with patch.object(history_versions.subprocess, 'run', side_effect=FileNotFoundError):
            history_versions.look_quietly(self.root)
        self.assertEqual(len(self.texts()), 1)

    def test_start_and_stop_but_not_a_restart(self):
        states = iter([True, False, False, True])
        import app_lifecycle_notifications
        with patch.object(services, 'is_running', lambda slug: next(states)), patch.object(base, 'require_deployed'), patch.object(app_lifecycle_notifications, 'run_command'):
            for action in ('stop', 'stop', 'start', 'restart'):
                services._run_start(SimpleNamespace(cmd=action, slug='nextcloud'))
        self.assertEqual(self.texts()[1:], ['Nextcloud was stopped', 'Nextcloud was started'])


if __name__ == '__main__':
    unittest.main()
