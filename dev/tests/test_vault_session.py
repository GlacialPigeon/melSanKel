"""The sign-in to Vaultwarden that is used later (src/vault_session.py, finding 130), with a terminal and a program in the place of `mlsk`."""
import contextlib
import io
import os
import pty
import select
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import selftest
import vault_session
import vault_sync
import watch

PROGRAM = r'''#!/usr/bin/env python3
import os, sys
if sys.argv[2] == 'vault-open':
    try:
        answer = input(f'Master password ({sys.argv[4]}): ')
    except KeyboardInterrupt:
        sys.exit(3)
    os.write(int(sys.argv[3]), answer.encode())
else:
    print('saved with', os.environ['BW_SESSION'], sys.argv[2])
'''


class Session(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.program = Path(folder.name) / 'mlsk'
        self.program.write_text(PROGRAM)
        self.program.chmod(0o755)

    def on_a_terminal(self, typed):
        """What `sign_in` and `save` do when a person types this."""
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                vault_session.PROGRAM = str(self.program)
                vault_session._as_person = dict
                session = vault_session.sign_in(False)
                print('session', repr(session), flush=True)
                print('result', vault_session.save(session), flush=True)
                os._exit(0)
            finally:
                os._exit(1)
        text, sent = '', False
        while select.select([terminal], [], [], 20)[0]:
            try:
                data = os.read(terminal, 4096)
            except OSError:
                break
            if not data:
                break
            text += data.decode()
            if not sent and 'Master password (more): ' in text:
                sent = True
                os.write(terminal, typed)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0, text)
        os.close(terminal)
        return text.replace('\r', '')

    def test_the_session_is_used_again(self):
        text = self.on_a_terminal(b'abc123==\n')
        self.assertIn("session 'abc123=='\n", text)
        self.assertIn('saved with abc123== vault-save\nresult True\n', text)

    def test_ctrl_c_ends_only_the_question(self):
        text = self.on_a_terminal(b'\x03')
        self.assertIn("session ''\nresult False\n", text)
        self.assertNotIn('Traceback', text)

    def test_ctrl_c_before_the_first_question(self):
        import cli.vault
        import terminal_format

        def stopped(_what):
            terminal_format.output('  Your master password is used only for this sign-in and is not kept.')
            terminal_format.blank_line()
            sys.stdout.write('^C')  # the terminal does that
            raise KeyboardInterrupt
        screen = io.StringIO()
        with patch.object(cli.vault, 'vault_sign_in', stopped), contextlib.redirect_stdout(screen), self.assertRaises(SystemExit):
            cli.vault._run_vault_open(SimpleNamespace(answer=0, number='one'))
        self.assertTrue(screen.getvalue().endswith('is not kept.\n\n^C\n\n'), repr(screen.getvalue()))

    def test_nobody_can_type(self):
        with patch.object(vault_session.sys, 'stdin', io.StringIO()):
            self.assertEqual(vault_session.sign_in(True), '')

    def test_root_goes_on_as_the_account_of_the_installation(self):
        import pwd
        account = pwd.getpwuid(os.getuid())
        with patch.object(vault_session.os, 'geteuid', lambda: 0), patch.object(vault_session.catalogue, 'USER_UID', account.pw_uid):
            found = vault_session._as_person()
        self.assertEqual((found['user'], found['group'], found['env']['HOME'], found['env']['USER']), (account.pw_uid, account.pw_gid, account.pw_dir, account.pw_name))


class Reminder(unittest.TestCase):
    """Whoever closed the window did not hear of it again."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / 'pihole').mkdir()
        names = patch('app_registry.names', lambda root: {'pihole': 'Pi-hole'})
        names.start()
        self.addCleanup(names.stop)

    def watch(self, later):
        made = vault_sync.new_password(self.root, 'pihole')
        now = made.stat().st_mtime + later if made.exists() else 0
        return watch.check_vault_logins(SimpleNamespace(host=SimpleNamespace(root=self.root), now=now))[0]

    def test_all_of_them(self):
        self.assertEqual(self.watch(0).state, 'ok')
        self.assertEqual(selftest.vault_logins_check(SimpleNamespace(stacks=self.root)), [])
        vault_sync.new_password(self.root, 'pihole').touch()
        self.assertEqual(self.watch(600).state, 'ok', 'the person may still be at it')
        late = self.watch(3700)
        self.assertEqual((late.state, late.title('warning')), ('warning', 'New passwords are not in Vaultwarden yet'))
        self.assertIn('Pi-hole.', late.text)
        self.assertIn('Save them: mlsk vault sync', late.text)
        found, = selftest.vault_logins_check(SimpleNamespace(stacks=self.root))
        self.assertEqual((found.status, found.detail), (selftest.WARNING, 'not saved there yet: Pi-hole. Save them: mlsk vault sync'))


if __name__ == '__main__':
    with contextlib.suppress(KeyboardInterrupt):
        unittest.main()
