"""`mlsk password change`: a new password for a service of the server. With real containers: dev/experiments/p17_passwords.sh."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import beszel_api
import catalogue
import cli.base as base
import cli.password as command
import history
import kuma_api
import plugins
import service_password
import vault_sync

SLUGS = ['pihole', 'beszel', 'uptime-kuma', 'urbackup', 'nginx-proxy-manager', 'wud']


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / '_lab').mkdir()
        for slug in (*SLUGS, 'autokuma'):
            (self.root / slug).mkdir()
            (self.root / slug / '.env').write_text('OTHER="1"\n')
        self.calls = []
        for item in (patch.object(base, 'ROOT', self.root), patch.object(base, 'apps', lambda: [{'slug': slug} for slug in SLUGS]),
                     patch.object(service_password.backup_manager, 'operation_lock', contextlib.nullcontext),
                     patch.object(base, 'compose', lambda *args, **_: self.calls.append(args)), patch.object(command.services, 'is_running', lambda _: True)):
            item.start()
            self.addCleanup(item.stop)

    def env(self, slug):
        return catalogue.read_env(self.root / slug / '.env')

    def test_every_service_of_it_can_get_a_new_password(self):
        self.assertEqual([module.ID for module in command.offered()], SLUGS)
        self.assertEqual({module.ID for module in plugins.load('services') if hasattr(module, 'FOR_IT')}, set(SLUGS))

    def test_settings_that_do_not_work_are_taken_back(self):
        base.env_update('pihole', {'KEY': 'old'})
        with self.assertRaisesRegex(RuntimeError, 'no'):
            service_password.with_settings('pihole', {'KEY': 'new'}, lambda: (_ for _ in ()).throw(RuntimeError('no')))
        self.assertEqual(self.env('pihole'), {'OTHER': '1', 'KEY': 'old'})
        self.assertEqual([args[:2] for args in self.calls], [('pihole', 'up')] * 2)
        service_password.with_settings('pihole', {'KEY': 'new'})
        self.assertEqual(self.env('pihole')['KEY'], 'new')

    def test_one_that_fails_does_not_stop_the_rest(self):
        history.installed(self.root, '1')
        seen = []

        def change(new):
            seen.append(new)
        good, bad = SimpleNamespace(ID='pihole', LABEL='Pi-hole', change_password=change), SimpleNamespace(ID='wud', LABEL="What's Up Docker", change_password=lambda _: (_ for _ in ()).throw(RuntimeError('It said no\nmore')))
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen):
            self.assertEqual(command.change([bad, good]), [good])
        text = screen.getvalue()
        self.assertIn(" What's Up Docker keeps the old password: It said no\n", text)
        self.assertIn(' Pi-hole has a new password', text)
        self.assertIn('mlsk password change wud', text)
        self.assertNotIn(seen[0], text)
        self.assertEqual(len(seen[0]), 24)
        self.assertTrue(vault_sync.new_password(self.root, 'pihole').exists())
        self.assertFalse(vault_sync.new_password(self.root, 'wud').exists())
        self.assertEqual([item['text'] for item in history.load(self.root, history.CHANGES)][1:], ['Pi-hole got a new password'])

    def test_the_command(self):
        for given, chosen in ((['Pi-hole'], 'pihole'), (['uptime-kuma'], 'uptime-kuma'), (["What's", 'Up', 'Docker'], 'wud')):
            with patch.object(command, 'change_and_save', side_effect=lambda modules: [*modules]) as change:
                command._run_password(SimpleNamespace(action='change', service=given))
            self.assertEqual([module.ID for module in change.call_args[0][0]], [chosen])
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            command._run_password(SimpleNamespace(action='change', service=['nextcloud']))
        screen = io.StringIO()
        with patch.object(command, 'choice', lambda _: '7'), contextlib.redirect_stdout(screen):
            command._run_password(SimpleNamespace(action='change', service=[]))
        self.assertIn('  [1] Pi-hole\n', screen.getvalue())
        self.assertIn('  [7] Cancel\n', screen.getvalue())

    def flow(self, sessions, answers='', saved=True, modules=('Pi-hole', 'Beszel'), terminal=True):
        """(what came back, what happened in which order, the screen)"""
        happened, screen, answers = [], io.StringIO(), [*answers]
        sessions, modules = [*sessions], [SimpleNamespace(ID=name.lower(), LABEL=name) for name in modules]
        with patch.object(command.vault_session, 'sign_in', lambda one: happened.append('sign in') or (sessions.pop(0) if sessions else '')), \
                patch.object(command.vault_session, 'save', lambda session: happened.append(('save', session)) or bool(session) and saved), \
                patch.object(command, 'change', lambda chosen: happened.append('change') or chosen), patch.object(command, 'choice', lambda _: answers.pop(0)), \
                patch.object(command.sys, 'stdin', SimpleNamespace(isatty=lambda: terminal)), contextlib.redirect_stdout(screen):
            done = command.change_and_save(modules)
        self.assertEqual(answers, [])
        return done and len(done), happened, ' '.join(screen.getvalue().split())

    def test_the_sign_in_comes_first(self):
        """Finding 130: whoever stopped at the sign-in had the new passwords on the server and the old ones in Vaultwarden."""
        self.assertEqual(self.flow(['S']), (2, ['sign in', 'change', ('save', 'S')], ''))
        done, happened, text = self.flow(['', 'S'], '1')
        self.assertEqual((done, happened), (2, ['sign in', 'sign in', 'change', ('save', 'S')]))
        self.assertIn('You are not signed in to Vaultwarden. No password was changed yet. [1] Sign in again [2] Change them anyway, and save them in Vaultwarden later [3] I will do it myself', text)
        done, happened, text = self.flow([''], '2')
        self.assertEqual((done, happened), (2, ['sign in', 'change', ('save', '')]))
        self.assertTrue(text.endswith('The new passwords are not in Vaultwarden yet. Save them with: mlsk vault sync'), text)
        self.assertEqual(self.flow([''], '3')[:2], (None, ['sign in']))
        self.assertIn('The new password is not in Vaultwarden yet. Save it with: mlsk vault sync', self.flow(['S'], saved=False, modules=['Pi-hole'])[2])
        self.assertIn('[2] Change it anyway, and save it in Vaultwarden later [3] Cancel', self.flow([''], '3', modules=['Pi-hole'])[2])
        self.assertEqual(self.flow([], terminal=False)[1], ['sign in', 'change', ('save', '')], 'a script is not asked')

    def test_stopped_in_the_middle(self):
        history.installed(self.root, '1')

        def stopped(_new):
            raise KeyboardInterrupt
        first, second, third = (SimpleNamespace(ID=name, LABEL=name, change_password=how) for name, how in (('pihole', lambda _new: None), ('wud', stopped), ('beszel', lambda _new: self.fail('it goes on'))))
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen):
            self.assertEqual(command.change([first, second, third]), [first])
        self.assertIn('mlsk password change wud\n    mlsk password change beszel\n', screen.getvalue())

    def test_what_waits_for_vaultwarden(self):
        self.assertEqual(vault_sync.not_saved(self.root, {}), {})
        vault_sync.new_password(self.root, 'pihole').touch()
        self.assertEqual([*vault_sync.not_saved(self.root, {'pihole': 'Pi-hole'})], ['Pi-hole'])

    def test_kuma(self):
        sent = []
        kuma_api.change_password(lambda script, payload: sent.append(json.loads(payload)) or (0, '{"ok": true, "result": {}}', ''), 'admin', 'old', 'new')
        self.assertEqual({key: sent[0][key] for key in ('op', 'username', 'password', 'new_password')}, {'op': 'change-password', 'username': 'admin', 'password': 'old', 'new_password': 'new'})
        with self.assertRaises(kuma_api.KumaError):
            kuma_api.change_password(lambda *_: (0, '{"ok": false, "step": "password", "message": "no"}', ''), 'admin', 'old', 'new')

    def test_beszel_also_changes_the_administrator_of_its_database(self):
        sent, refuse = [], []

        def request(address, method, path, data=None, token=None, opener=None):
            if method == 'PATCH':
                sent.append((path.split('/')[3], token, data['password']))
            if any(text in method + path for text in refuse):
                raise beszel_api.BeszelError('Beszel answered HTTP 400 for it.')
            return {'token': 'root' if '_superusers' in path else 'user', 'record': {'id': 'x'}}
        with patch.object(beszel_api, 'request', request):
            beszel_api.change_password('a', 'e', 'old', 'new')
            self.assertEqual(sent, [('users', 'root', 'new'), ('_superusers', 'root', 'new')])
            sent.clear()
            refuse.append('PATCH/api/collections/_superusers')
            with self.assertRaises(beszel_api.BeszelError):
                beszel_api.change_password('a', 'e', 'old', 'new')
            self.assertEqual(sent[-1], ('users', 'root', 'old'), 'both or none')
            sent.clear()
            refuse[:] = ['POST/api/collections/_superusers']
            with self.assertRaisesRegex(beszel_api.BeszelError, 'has another password'):
                beszel_api.change_password('a', 'e', 'old', 'new')
            self.assertEqual(sent, [])


if __name__ == '__main__':
    unittest.main()
