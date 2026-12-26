"""`mlsk mail devices`: a printer or a camera sends its mail to Mailpit, only when the person wants it."""
import contextlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import catalogue
from _sample_config import sample_config
from cli import mail
from test_output_rules import shown

SERVER = sample_config()['network']['host_ip']
HERE, LAN = '127.0.0.1::1025', SERVER + ':1025:1025'


class MailDevices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        catalogue.render(self.root, permissions=False, config=sample_config())
        self.starts, self.refuse = [], False

    def address(self):
        return catalogue.read_env(self.root / 'mailpit/.env').get('SMTP_PUBLISH')

    def go(self, value=None):
        def compose(*arguments):
            self.starts.append(self.address())
            if self.refuse and self.address() == LAN:
                raise RuntimeError('address already in use')
        with patch.object(mail.base, 'ROOT', self.root), patch.object(mail.base, 'HOST', SERVER), patch.object(mail.base, 'require_root'), \
                patch.object(mail.base, 'compose', side_effect=compose), patch.object(mail.backup_manager, 'operation_lock', contextlib.nullcontext):
            return shown(mail._run, type('Arguments', (), {'action': 'devices', 'value': value}))

    def test_only_this_server_until_it_is_turned_on(self):
        import yaml
        service = yaml.safe_load((self.root / 'mailpit/compose.yaml').read_text())['services']['app']
        self.assertEqual((service['ports'], self.address()), (['${SMTP_PUBLISH}'], HERE))
        env = catalogue.read_env(self.root / 'mailpit/.env')
        self.assertEqual((env['MP_SMTP_AUTH_ACCEPT_ANY'], env['MP_SMTP_AUTH_ALLOW_INSECURE'], env['MP_SMTP_RELAY_ALL'], env['MP_TAGS_USERNAME']), ('true', 'true', 'false', 'true'))
        self.assertEqual(self.go(), '  i Devices in your network cannot send mail to this server. Turn it on:\n\n    sudo mlsk mail devices on\n')

    def test_on_and_off(self):
        self.assertEqual(self.go('on'), f"""  \u2713 Devices in your network can send mail to this server

  Server  {SERVER}
  Port    1025, without encryption and password

  If the device wants a username and a password, write any. The username is
  shown beside its mail.
  The mail never leaves this server. Anyone in your network can send it.
  Turn it off: sudo mlsk mail devices off
""")
        self.assertEqual(self.address(), LAN)
        self.assertIn('can send mail to this server. Turn it off:', self.go())
        self.assertEqual(self.go('off'), '  \u2713 Devices in your network can no longer send mail to this server\n')
        self.assertEqual((self.address(), self.starts), (HERE, [LAN, HERE]))
        self.assertEqual(self.go('off'), '  i It was off already\n')

    def test_a_port_that_another_program_has_changes_nothing(self):
        self.refuse = True
        with self.assertRaisesRegex(RuntimeError, 'in use'):
            self.go('on')
        self.assertEqual((self.address(), self.starts), (HERE, [LAN, HERE]), 'Mailpit runs again as before')

    def test_an_older_installation_says_so(self):
        path = self.root / 'mailpit/.env'
        path.write_text('\n'.join(line for line in path.read_text().splitlines() if 'SMTP_PUBLISH=' not in line) + '\n')
        with self.assertRaises(SystemExit):
            self.go('on')
        self.assertEqual(self.starts, [])


if __name__ == '__main__':
    unittest.main()
