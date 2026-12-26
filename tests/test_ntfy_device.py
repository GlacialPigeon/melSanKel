"""`mlsk ntfy-device`: a NAS, a script or another device of the person sends messages with a token of its own."""
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'src'), str(Path(__file__).parent)]
from cli import notify
from test_output_rules import shown

ENV = {'NTFY_ADMIN_USER': 'rpi', 'NTFY_ADMIN_PASSWORD': 'a', 'NTFY_PUBLISHER_USER': 'publisher', 'NTFY_PUBLISHER_PASSWORD': 'b',
       'NTFY_READER_USER': 'reader', 'NTFY_READER_PASSWORD': 'c'}


class Ntfy:
    """`ntfy ARGS` in the container: users with their access, as ntfy prints them."""
    def __init__(self):
        self.access = {'rpi': None, 'publisher': ['write-only access to topic lab-alerts', 'write-only access to topic lab-info'],
                       'reader': ['read-only access to topic lab-alerts', 'read-only access to topic lab-info'], 'friend': ['read-write access to topic lab-info']}
        self.tokens, self.calls, self.broken = {}, [], ''

    def __call__(self, args, password=None):
        self.calls.append(args)
        if self.broken and args[0] == self.broken:
            return 1, 'broken'
        match args:
            case ['user', 'list']:
                lines = []
                for name, access in self.access.items():
                    lines.append(f'user {name} (role: {"admin" if access is None else "user"}, tier: none)')
                    lines += ['- ' + line for line in (['read-write access to all topics (admin role)'] if access is None else access or ['no topic-specific permissions'])]
                return 0, '\n'.join([*lines, 'user * (role: anonymous, tier: none)', '- no topic-specific permissions', '- no access to any (other) topics (server config)'])
            case ['user', 'add', '--role=user', name]:
                assert password
                self.access[name] = []
            case ['access', name, topic, 'write-only']:
                self.access[name].append(f'write-only access to topic {topic}')
            case ['token', 'add', '--label=device', name]:
                self.tokens[name] = 'tk_abc' + name
                return 0, f'token tk_abc{name} created for user {name}, never expires'
            case ['user', 'remove', name]:
                del self.access[name]
            case _:
                raise AssertionError(args)
        return 0, ''


class Device(unittest.TestCase):
    def setUp(self):
        self.ntfy = Ntfy()

    def run_it(self, action, name=None, running=True):
        with patch.object(notify, '_ntfy_runner', self.ntfy), patch.object(notify.base, 'require_root'), patch.object(notify, 'read_env', return_value=ENV), \
                patch.object(notify.services, 'is_running', return_value=running), patch.object(notify.catalogue, 'DOMAIN', 'lab.example.org'):
            self.code = 0

            def call():
                try:
                    notify._run_ntfy_device(type('Arguments', (), {'action': action, 'name': name}))
                except SystemExit as stop:
                    self.code = stop.code
            return shown(call)

    def test_from_the_first_device_to_the_last(self):
        self.assertEqual(self.run_it('list'), '  i No device can send messages yet\n')
        self.assertEqual(self.run_it('add', 'nas'), """  ✓ nas can send messages

  Address  https://ntfy.lab.example.org/lab-info
  Token    tk_abcnas

  The token is shown only now. Enter both on the device.
  Remove it: sudo mlsk ntfy-device remove nas
""")
        self.assertEqual(self.ntfy.access['nas'], ['write-only access to topic lab-info'], 'it can read nothing')
        self.run_it('add', 'backup-script')
        self.assertEqual(self.run_it('list'), '  backup-script\n  nas\n')
        self.assertIn('nas is there already. For a new token, remove it first:\n\n    sudo mlsk ntfy-device remove nas\n', self.run_it('add', 'nas'))
        self.assertEqual(self.run_it('remove', 'nas'), '  ✓ nas can no longer send messages\n')
        self.assertNotIn('nas', self.ntfy.access)

    def test_the_users_of_ntfy_itself_are_safe(self):
        for name in ('rpi', 'publisher', 'reader', 'friend'):
            self.assertIn(f'There is no device {name}.', self.run_it('remove', name))
            self.assertEqual(self.code, 1)
        for name in ('rpi', 'publisher', 'reader'):
            self.assertIn(f'ntfy uses the name {name} itself.', self.run_it('add', name))
        self.assertEqual(len(self.ntfy.access), 4)

    def test_a_wrong_command(self):
        self.assertIn('small letters', self.run_it('add', 'My NAS'))
        for action, name in (('add', None), ('remove', None), ('list', 'nas')):
            self.assertIn('Use one of:', self.run_it(action, name))
        self.assertIn('ntfy is not running.', self.run_it('add', 'nas', running=False))
        self.assertEqual(self.ntfy.tokens, {})

    def test_nothing_stays_when_the_token_cannot_be_made(self):
        self.ntfy.broken = 'token'
        text = self.run_it('add', 'nas')
        self.assertEqual((self.code, 'nas' in self.ntfy.access), (1, False))
        self.assertIn('creating the token failed', text)


class Browser(unittest.TestCase):
    KEYS = 'Web Push keys generated. Add the following lines to your config file:\n\nweb-push-public-key: ' + 'B' * 87 + '\nweb-push-private-key: ' + 'p' * 43 + '\nweb-push-file: /var/cache/ntfy/webpush.db # or similar\n'

    def init(self, env, answer):
        calls = []
        with patch.object(notify, '_ntfy_runner', lambda args, password=None: calls.append(args) or answer), patch.object(notify, 'read_env', return_value=env), \
                patch.object(notify.base, 'env_update', lambda slug, values: calls.append(values)), patch.object(notify.base, 'compose', lambda *args: calls.append(args[:3])), \
                patch.object(Path, 'exists', return_value=True), patch.object(notify.notifications, 'ntfy_token_valid', return_value=True):
            notify.ntfy_init()
        return calls

    def test_ntfy_makes_its_keys_once(self):
        env = {**ENV, 'NTFY_PUBLISHER_TOKEN': 'tk_x', 'NTFY_WEB_PUSH_PUBLIC_KEY': ''}
        self.assertEqual(self.init(env, (0, self.KEYS)), [['webpush', 'keys'], {'NTFY_WEB_PUSH_PUBLIC_KEY': 'B' * 87, 'NTFY_WEB_PUSH_PRIVATE_KEY': 'p' * 43}, ('ntfy', 'up', '-d')])
        self.assertEqual(self.init({**env, 'NTFY_WEB_PUSH_PUBLIC_KEY': 'B' * 87}, (0, self.KEYS)), [], 'the keys stay: the browsers know them')
        self.assertEqual(self.init(env, (1, 'unknown command')), [['webpush', 'keys']], 'without keys everything else works')
        without = {key: value for key, value in env.items() if 'WEB_PUSH' not in key}
        self.assertEqual(self.init(without, (0, self.KEYS)), [], 'an installation without the setting')

    def test_the_second_start_is_not_another_line_of_the_list(self):
        """Found on the Raspberry Pi: step 7 listed ntfy twice, once more after it had made its keys."""
        env = {**ENV, 'NTFY_PUBLISHER_TOKEN': 'tk_x', 'NTFY_WEB_PUSH_PUBLIC_KEY': ''}

        def start(code):
            import tempfile
            with tempfile.TemporaryDirectory() as folder, patch.object(notify, '_ntfy_runner', lambda *_a, **_k: (0, self.KEYS)), \
                    patch.object(notify, 'read_env', return_value=env), patch.object(notify.base, 'env_update'), \
                    patch.object(notify.base, 'app', return_value={'slug': 'ntfy', 'name': 'ntfy'}), patch.object(notify.base, 'IN_LIST', True), \
                    patch.object(notify.base, '_LISTED', True), patch.object(notify.base, 'compose_command', lambda *_a: ['sh', '-c', f'echo output; exit {code}']), \
                    patch.object(notify.base, 'ROOT', Path(folder)), patch.object(notify.notifications, 'ntfy_token_valid', return_value=True):
                (Path(folder) / '_lab').mkdir()
                marker = Path(folder) / 'ntfy/data/cache/.admin-initialized'
                marker.parent.mkdir(parents=True)
                marker.touch()
                return shown(notify.ntfy_init)
        self.assertEqual(start(0), '')
        with self.assertRaisesRegex(RuntimeError, 'Starting ntfy failed'):
            start(1)

    def test_the_settings_are_complete(self):
        import tempfile
        import catalogue
        from _sample_config import sample_config
        with tempfile.TemporaryDirectory() as folder:
            catalogue.render(Path(folder), permissions=False, config=sample_config())
            env = catalogue.read_env(Path(folder) / 'ntfy/.env')
            compose = (Path(folder) / 'ntfy/compose.yaml').read_text()
        self.assertEqual((env['NTFY_WEB_PUSH_PUBLIC_KEY'], env['NTFY_WEB_PUSH_PRIVATE_KEY'], env['NTFY_WEB_PUSH_FILE']), ('', '', '/var/cache/ntfy/webpush.db'))
        self.assertTrue(re.fullmatch(r'\S+@\S+', env['NTFY_WEB_PUSH_EMAIL_ADDRESS']))
        self.assertEqual(len(re.findall(r'NTFY_WEB_PUSH_\w+: \$\{NTFY_WEB_PUSH_\w+\}', compose)), 4)


if __name__ == '__main__':
    unittest.main()
