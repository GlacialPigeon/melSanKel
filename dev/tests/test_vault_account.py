#!/usr/bin/env python3
"""Step 8 checks that the Vaultwarden account exists before it closes registration, and a failed sign-in says how to get out."""
import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import vault_account  # noqa: E402
import vault_sync  # noqa: E402
from _shell_fixture import executable, fixture, terminal  # noqa: E402

MISSING = 'There is no Vaultwarden account yet'
READY = 'Your Vaultwarden account is ready'


class Count(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='melsankel-vault-')
        self.addCleanup(folder.cleanup)
        self.stacks = Path(folder.name)
        (self.stacks / 'vaultwarden/data').mkdir(parents=True)
        self.path = self.stacks / 'vaultwarden/data/db.sqlite3'

    def service(self):
        """The running service: write-ahead log, connection open for the whole test."""
        live = sqlite3.connect(self.path)
        self.addCleanup(live.close)
        live.execute('PRAGMA journal_mode=WAL')
        live.execute('CREATE TABLE users (uuid TEXT, password_hash BLOB NOT NULL)')
        live.commit()
        return live

    def test_none_invited_and_real(self):
        live = self.service()
        self.assertEqual(vault_account.count(self.stacks), 0)
        live.execute("INSERT INTO users VALUES ('invited', x'')")
        live.commit()
        self.assertEqual(vault_account.count(self.stacks), 0)
        live.execute("INSERT INTO users VALUES ('owner', x'0102')")
        live.commit()  # still only in the write-ahead log
        self.assertEqual(vault_account.count(self.stacks), 1)

    def test_unreadable_is_unknown_and_nothing_is_created(self):
        self.assertIsNone(vault_account.count(self.stacks))
        self.assertFalse(self.path.exists())
        self.path.write_text('not a database, only some text that is long enough to be read as a header')
        self.assertIsNone(vault_account.count(self.stacks))
        self.path.unlink()
        sqlite3.connect(self.path).close()  # no table
        self.assertIsNone(vault_account.count(self.stacks))


class Step(unittest.TestCase):
    def go(self, counts, answers=()):
        """`counts`: how many accounts there are, one per look; the last one stays. Returns the screen and whether it paused."""
        counts, answers, screen, paused = list(counts), list(answers), io.StringIO(), False

        def answer(_prompt=''):
            if not answers:
                raise EOFError
            return answers.pop(0)
        with patch.object(vault_account, 'count', lambda _s: counts.pop(0) if len(counts) > 1 else counts[0]), \
                patch('builtins.input', answer), patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), \
                contextlib.redirect_stdout(screen):
            try:
                vault_account.step('/x', 'lab.duckdns.org')
            except vault_account.interaction.Paused:
                paused = True
        self.assertEqual(answers, [])
        return screen.getvalue(), paused

    def test_the_account_is_created_and_checked(self):
        text, paused = self.go([0, 1], ['1'])
        self.assertFalse(paused)
        self.assertIn('create your account:\n\n    https://vault.lab.duckdns.org\n\n  Write the master password down.', text)
        self.assertIn('  [1] Done, check it\n  [2] Pause installation\n', text)
        self.assertIn('  ✓ ' + READY + '\n', text)

    def test_an_account_that_exists_asks_nothing(self):
        self.assertEqual(self.go([1])[0].strip(), '✓ ' + READY)

    def test_without_an_account_it_does_not_go_on(self):
        text, paused = self.go([0], ['1', '1', '1'])
        self.assertTrue(paused)
        self.assertEqual((text.count(MISSING), text.count('[1] Check again'), text.count(READY)), (3, 3, 0))
        text, paused = self.go([0, 0, 1], ['1', '1'])
        self.assertFalse(paused)
        self.assertEqual(text.count(MISSING), 1)

    def test_a_check_that_fails_asks_the_owner(self):
        text, paused = self.go([None], ['1', '1'])
        self.assertFalse(paused)
        self.assertIn('could not be checked. Can you sign in at https://vault.lab.duckdns.org?', ' '.join(text.split()))
        self.assertNotIn(MISSING, text)
        self.assertTrue(self.go([None], ['1', '2'])[1])

    def test_pause(self):
        for answers in (['2'], [], ['1', '2']):
            self.assertTrue(self.go([0], answers)[1])


class Flow(unittest.TestCase):
    """The real orchestrator with every phase before the account already done."""

    def run_flow(self, code, *, channel=None, done=()):
        """`code`: how the step with the account ends. `channel` and `done`: another setting, more finished phases."""
        folder = tempfile.TemporaryDirectory(prefix='melsankel-account-')
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        env = fixture(root)
        trace = root / 'trace'
        with (root / 'scripts/common.sh').open('a') as out:
            out.write('\ncheck_host() { :; }\n')
        executable(root, 'id', 'echo docker\n')
        executable(root, 'docker', 'exit 0\n')
        executable(root, 'sudo', 'if [[ "$1" == -n || "$1" == -v ]]; then exit 0; fi\nexec "$@"\n')
        executable(root, 'mlsk', f'echo "mlsk $*" >>"{trace}"\n[[ "$*" != "vault connect" ]] || exit 3\n')
        executable(root, 'python3', f'''case "$1" in
 */phase_state.py|*/installer_storage.py|*/host_guard.py) exit 0 ;;
 */vault_account.py) echo "account $3" >>"{trace}"; exit {code} ;;
esac
exec "{sys.executable}" "$@"
''')
        (root / 'scripts/permissions.sh').write_text('exit 0\n')
        for name in ('preflight', 'system', 'vault-cli', 'images', 'generate', 'dns-core', 'stable-ip', 'outside',
                     'domain-cert', 'core', 'monitoring', 'ntfy-started', 'ntfy-initialized', 'kuma-connected',
                     'wud-started', 'beszel-started', 'extras-started', 'homepage-started'):
            (root / f'state/{name}.done').touch()
        for name in done:
            (root / f'state/{name}.done').touch()
        if channel:
            for name in {'telegram': ('ntfy-started', 'ntfy-initialized')}.get(channel, ()):
                (root / f'state/{name}.done').unlink()
            config = root / 'config/config.toml'
            text = config.read_text()
            config.write_text(re.sub(r'channel = ".*?"', f'channel = "{channel}"', text))
            self.assertIn(f'channel = "{channel}"', config.read_text())
        result, output = terminal(['bash', str(ROOT / 'scripts/continue.sh'), str(root)], env, '')
        lines = trace.read_text().splitlines() if trace.exists() else []
        self.output = output
        return result, lines, (root / 'state/vault-account.done').exists()

    def test_registration_is_closed_and_the_logins_are_saved_right_after_the_account(self):
        code, lines, done = self.run_flow(0)
        self.assertEqual((code, done), (0, True))
        self.assertEqual([line.split()[0] for line in lines[:1]], ['account'])
        self.assertEqual(lines[1:], ['mlsk vault signups close', 'mlsk vault connect'])

    def test_a_channel_that_is_not_used_does_not_leave_a_step_unfinished(self):
        shared = ('vault-account', 'vault-signups-closed', 'vault-connected', 'wud-connected', 'kuma-channels')
        for channel, own in (('ntfy', 'ntfy-ready'), ('telegram', 'telegram-connected')):
            self.run_flow(0, channel=channel, done=(*shared, own))
            self.assertNotIn('STEP 6/10', self.output, channel)
            self.assertNotIn('STEP 7/10', self.output, channel)
            self.assertIn('STEP 9/10', self.output, channel)

    def test_registration_stays_open_without_an_account(self):
        for code in (3, 1):  # a pause and a crash
            result, lines, done = self.run_flow(code)
            self.assertEqual((result, done), (0 if code == 3 else 1, False))
            self.assertNotIn('mlsk vault signups close', lines)


class SignIn(unittest.TestCase):
    def sync(self, state, wrong=99, answers=None, again=()):
        """`wrong`: how many sign-ins are refused. A list in `answers` collects the questions with their default. `again`: what is chosen
        after three refusals; then `Not now`."""
        chosen = iter(again)
        calls, refused = [], []
        self.calls = calls
        emails = iter(['typo@example.org'] if answers is not None else [])

        def cli(args, env, input_text=None, ok=True):
            calls.append(args[0])
            if args[0] in ('login', 'unlock'):
                if ok:
                    raise RuntimeError('generic')
                if len(refused) >= wrong:
                    return types.SimpleNamespace(returncode=0, stdout='session', stderr='')
                refused.append(args)
                return types.SimpleNamespace(returncode=1, stdout='', stderr='secret detail')
            if args[0] == 'list':
                return types.SimpleNamespace(returncode=0, stdout='[]', stderr='')
            if args[0] in ('encode', 'create'):
                return types.SimpleNamespace(returncode=0, stdout='{"id": "f"}', stderr='')
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(state), stderr='')

        def ask(what, default=None, **_):
            if answers is not None:
                answers.append((what, default))
            return 'pass' if 'password' in what else next(emails, 'me@example.org')

        answer = types.SimpleNamespace(status=200)
        shown, errors = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as home, patch.object(vault_sync, 'cli', cli), \
                patch.object(vault_sync.os, 'geteuid', lambda: 1000), patch.object(vault_sync.Path, 'home', lambda: Path(home)), \
                patch.object(vault_sync, 'load_setup', dict), patch.object(vault_sync.catalogue, 'configure', lambda _: None), \
                patch.object(vault_sync.catalogue, 'DOMAIN', 'example.duckdns.org'), patch.object(shutil, 'which', lambda _: '/bin/bw'), \
                patch.object(vault_sync.socket, 'getaddrinfo', lambda *_: []), \
                patch.object(vault_sync.urllib.request, 'urlopen', lambda *_, **__: contextlib.nullcontext(answer)), \
                patch.object(vault_sync, 'ask', ask), patch.object(vault_sync, 'choice', lambda *_, **__: next(chosen, '2')), \
                contextlib.redirect_stdout(shown), contextlib.redirect_stderr(errors), \
                (self.assertRaises(SystemExit) if wrong > 2 + 3 * len(again) else contextlib.nullcontext()) as stop:
            vault_sync.sync(Path(home), [], lambda _: {})
        if stop:
            self.assertEqual(stop.exception.code, 1)
        self.assertEqual(calls[-1], 'lock')
        text = ' '.join((shown.getvalue() + errors.getvalue()).split())
        self.assertNotIn('secret detail', text)
        return text

    def test_failed_login_names_the_way_to_create_the_account(self):
        text = self.sync({'status': 'unauthenticated'})
        self.assertIn('allow new accounts first: sudo mlsk vault signups open 15 Then create it here and try again: https://vault.example.duckdns.org', text)

    def test_a_wrong_password_is_asked_again(self):
        answers = []
        text = self.sync({'status': 'unauthenticated'}, wrong=2, answers=answers)
        self.assertEqual(text.count('did not accept the sign-in'), 2)
        self.assertIn('needs your Vaultwarden account to save the logins', text)
        self.assertIn('The logins of all services are in Vaultwarden already', text)
        self.assertEqual([default for what, default in answers if 'email' in what], [None, 'typo@example.org', 'me@example.org'])

    def test_after_three_attempts_it_offers_another_one_in_the_same_place(self):
        text = self.sync({'status': 'unauthenticated'})
        self.assertEqual(self.calls.count('login'), 3)
        self.assertEqual(text.count('signups open 15'), 1)
        self.assertEqual(text.count('[1] Try again [2] Not now'), 1)
        text = self.sync({'status': 'unauthenticated'}, wrong=4, again='1')
        self.assertEqual((self.calls.count('login'), text.count('[1] Try again')), (5, 1))
        self.assertIn('are in Vaultwarden already', text)

    def test_not_now_during_the_installation_is_a_pause(self):
        with patch.dict(os.environ, {'MLSK_PHASE': 'vault-connected'}), patch.object(vault_sync, 'choice', lambda *_, **__: '2'), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(vault_sync.Paused):
            vault_sync._sign_in_failed('https://vault.example.org', False, True)

    def test_a_wrong_password_of_a_known_account_asks_only_for_the_password(self):
        answers = []
        state = {'status': 'locked', 'userEmail': 'me@example.org', 'serverUrl': 'https://vault.example.duckdns.org'}
        self.sync(state, wrong=2, answers=answers)
        self.assertEqual(['email' in what for what, _ in answers], [True, False, False, False])

    def test_a_locked_vault_with_another_account_is_signed_out_first(self):
        answers = []
        self.sync({'status': 'locked', 'userEmail': 'me@example.org', 'serverUrl': 'https://vault.example.duckdns.org'}, wrong=0, answers=answers)
        self.assertLess(self.calls.index('logout'), len(self.calls))
        self.assertEqual(answers[0][1], 'me@example.org')

    def test_failed_unlock_is_only_a_wrong_password(self):
        text = self.sync({'status': 'locked', 'userEmail': 'me@example.org', 'serverUrl': 'https://vault.example.duckdns.org'})
        self.assertIn('master password', text)
        self.assertNotIn('signups', text)


class Saved(unittest.TestCase):
    def test_the_new_entries_are_named_in_one_list(self):
        import catalogue
        noted, made = [], []
        progress = types.SimpleNamespace(note=noted.append)

        def cli(args, env, input_text=None, ok=True):
            text = {'folders': '[{"name":"melSanKel","id":"f"}]', 'items': '[{"name":"Beszel","folderId":"f","id":"b","notes":"https://github.com/GlacialPigeon/melSanKel"}]'}.get(args[-1], '{}')
            return types.SimpleNamespace(returncode=0, stdout=text, stderr='')
        values = {'wud': {'WUD_AUTH_ADMIN_USER': 'rpi', 'WUD_AUTH_ADMIN_PASSWORD': 'SECRET-A'},
                  'beszel': {'USER_EMAIL': 'me@example.org', 'USER_PASSWORD': 'SECRET-B'}}
        apps = [{'slug': 'wud', 'name': "What's Up Docker", 'url': 'https://wud.example.org/'}, {'slug': 'beszel', 'name': 'Beszel', 'url': ''}]
        with patch.object(vault_sync, 'cli', cli), patch.object(vault_sync, 'create', lambda kind, data, env: made.append(data)), \
                patch.object(catalogue, 'core_slugs', lambda: ('wud', 'beszel')):
            saved, changed = vault_sync._save(Path('/x'), apps, lambda path: values[path.parent.name], {}, progress)
        self.assertEqual((saved, changed, noted), (["What's Up Docker"], [], ["What's Up Docker"]))
        self.assertEqual([item['name'] for item in made], ["What's Up Docker"])

    def test_an_entry_that_exists_changes_only_with_a_password_that_melsankel_made(self):
        import catalogue
        repo = 'https://github.com/GlacialPigeon/melSanKel'
        items = [{'name': name, 'folderId': 'f', 'id': name, 'notes': 'mine ' + repo, 'login': {'username': 'x', 'password': 'OLD', 'totp': 'kept'}}
                 for name in ('ntfy', 'ntfy (phones)')]
        edited = []

        def cli(args, env, input_text=None, ok=True):
            text = {'folders': '[{"name":"melSanKel","id":"f"}]', 'items': json.dumps(items)}.get(args[-1], '{}')
            return types.SimpleNamespace(returncode=0, stdout=text, stderr='')
        values = {'NTFY_ADMIN_USER': 'rpi', 'NTFY_ADMIN_PASSWORD': 'OWN-NEW', 'NTFY_READER_USER': 'reader', 'NTFY_READER_PASSWORD': 'PHONE-NEW'}
        with tempfile.TemporaryDirectory() as name:
            marker = Path(name) / 'ntfy/data/cache/.admin-initialized'
            marker.parent.mkdir(parents=True)
            marker.touch()
            with patch.object(vault_sync, 'cli', cli), patch.object(vault_sync, 'edit_item', lambda item, env: edited.append(item)), \
                    patch.object(vault_sync, 'create', lambda *_: self.fail('no new entry')), patch.object(catalogue, 'core_slugs', lambda: ('ntfy',)):
                def save():
                    return vault_sync._save(Path(name), [{'slug': 'ntfy', 'name': 'ntfy', 'url': 'https://ntfy.example.org'}], lambda path: values, {}, None)
                self.assertEqual(save(), ([], ['ntfy (phones)']))
                item, = edited
                self.assertEqual((item['id'], item['notes']), ('ntfy (phones)', 'mine ' + repo))
                self.assertEqual(item['login'], {'username': 'x', 'password': 'PHONE-NEW', 'totp': 'kept'})
                items[1] = item
                self.assertEqual((save(), len(edited)), (([], []), 1), 'nothing is written when nothing changed')
                mark = vault_sync.new_password(Path(name), 'ntfy')  # deleted with its data and added again
                mark.touch()
                self.assertEqual((save(), edited[-1]['login']['password'], mark.exists()), (([], ['ntfy']), 'OWN-NEW', False))


if __name__ == '__main__':
    unittest.main()
