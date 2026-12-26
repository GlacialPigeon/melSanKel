"""5.8: rotation of the publisher token and the reader password (ntfy_admin and the WUD file)."""
import sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import ntfy_admin, notifications, catalogue

ENV = {'NTFY_ADMIN_USER': 'admin', 'NTFY_ADMIN_PASSWORD': 'a', 'NTFY_PUBLISHER_USER': 'publisher', 'NTFY_PUBLISHER_PASSWORD': 'p',
       'NTFY_READER_USER': 'reader', 'NTFY_READER_PASSWORD': 'r', 'NTFY_PUBLISHER_TOKEN': 'tk_old1'}


class Runner:
    def __init__(self, tokens=('tk_old1',), fail=None):
        self.calls, self.tokens, self.fail = [], list(tokens), fail

    def __call__(self, args, password=None):
        self.calls.append((list(args), password))
        if self.fail and args[:2] == self.fail:
            return 1, 'boom tk_secret99'
        if args[:2] == ['token', 'add']:
            self.tokens.append('tk_new2')
            return 0, 'token tk_new2 created'
        if args[:2] == ['token', 'list']:
            return 0, '\n'.join('token ' + t for t in self.tokens)
        if args[:2] == ['token', 'remove']:
            self.tokens.remove(args[3])
        return 0, ''


class Rotate(unittest.TestCase):
    def test_reader_password_goes_in_the_environment_not_the_arguments(self):
        run = Runner()
        ntfy_admin.new_password_for_reader(run, ENV, 'NewPass123')
        args, password = run.calls[0]
        self.assertEqual(args, ['user', 'change-pass', 'reader'])
        self.assertEqual(password, 'NewPass123')
        self.assertNotIn('NewPass123', ' '.join(args))

    def test_new_token_is_added_next_to_the_old_one(self):
        run = Runner()
        self.assertEqual(ntfy_admin.add_token(run, ENV), 'tk_new2')
        self.assertEqual(run.tokens, ['tk_old1', 'tk_new2'])

    def test_old_tokens_are_removed_and_the_new_one_stays(self):
        run = Runner(tokens=('tk_old0', 'tk_old1', 'tk_new2'))
        self.assertEqual(ntfy_admin.remove_other_tokens(run, ENV, 'tk_new2'), 2)
        self.assertEqual(run.tokens, ['tk_new2'])
        self.assertEqual(ntfy_admin.remove_other_tokens(run, ENV, 'tk_new2'), 0, 'safe to repeat')

    def test_a_failure_names_the_step_and_hides_tokens(self):
        run = Runner(fail=['token', 'add'])
        with self.assertRaises(ntfy_admin.NtfyError) as error:
            ntfy_admin.add_token(run, ENV)
        self.assertIn('creating the publisher token', str(error.exception))
        self.assertNotIn('tk_secret99', str(error.exception))

    def test_an_answer_without_a_token_is_an_error(self):
        run = Runner()
        run.__class__ = type('NoToken', (Runner,), {'__call__': lambda self, args, password=None: (0, 'created')})
        with self.assertRaises(ntfy_admin.NtfyError):
            ntfy_admin.add_token(run, ENV)


class WudFile(unittest.TestCase):
    def test_only_the_ntfy_tokens_change(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / 'wud').mkdir()
            path = folder / 'wud/notifications.env'
            path.write_text("WUD_LOG_LEVEL='debug'\nWUD_TRIGGER_NTFY_MEL_AUTH_TOKEN='tk_old1'\nWUD_TRIGGER_NTFY_MELFAIL_AUTH_TOKEN='tk_old1'\n"
                            "WUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN='123:abc'\n")
            with patch.object(notifications, 'root', return_value=folder):
                self.assertTrue(notifications.set_wud_ntfy_token('tk_new2'))
                self.assertFalse(notifications.set_wud_ntfy_token('tk_new2'), 'nothing left to change')
            values = catalogue.read_env(path)
            self.assertEqual(values['WUD_TRIGGER_NTFY_MEL_AUTH_TOKEN'], 'tk_new2')
            self.assertEqual(values['WUD_TRIGGER_NTFY_MELFAIL_AUTH_TOKEN'], 'tk_new2')
            self.assertEqual(values['WUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN'], '123:abc')
            self.assertEqual(values['WUD_LOG_LEVEL'], 'debug')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_a_file_written_with_sudo_stays_with_the_owner_of_its_folder(self):
        # a file of root cannot be read without sudo: `mlsk list` showed ERROR for What's Up Docker, `docker compose config` was refused
        import notifications
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('wud', '_lab'):
                (root / name).mkdir()
            (root / 'wud/notifications.env').write_text("WUD_TRIGGER_NTFY_MEL_AUTH_TOKEN='tk_old'\nWUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN='1:a'\nWUD_TRIGGER_TELEGRAM_MEL_CHATID='5'\n")
            owner = (root / 'wud').stat()
            for write in (lambda: notifications.set_wud_ntfy_token('tk_new'), lambda: notifications.set_wud_telegram({'token': '1:b', 'chat_id': 6}),
                          lambda: notifications.save_telegram({'token': '1:b', 'chat_id': 5, 'user_id': 5})):
                given = []
                with patch.object(notifications, 'root', lambda: root), patch.object(notifications.os, 'geteuid', lambda: 0), \
                        patch.object(notifications.os, 'chown', lambda path, uid, gid: given.append((uid, gid))):
                    write()
                self.assertEqual(given, [(owner.st_uid, owner.st_gid)])


if __name__ == '__main__':
    unittest.main()
