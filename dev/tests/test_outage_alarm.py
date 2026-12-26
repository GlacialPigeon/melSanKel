"""`mlsk outage-alarm`: the outside service that writes to the person when the server is off."""
import contextlib
import io
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import catalogue
import redact
from _sample_config import sample_config
from cli import outage
from test_output_rules import shown

ADDRESS = 'https://hc-ping.com/11111111-2222-3333-4444-555555555555'


class Service:
    """The outside service: `answer` is the body, or the code of an HTTP error, or None when nobody is there."""
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def open(self, request, timeout):
        self.asked.append(request.full_url)
        if self.answer is None:
            raise OSError('unreachable')
        if isinstance(self.answer, int):
            raise urllib.error.HTTPError(request.full_url, self.answer, 'x', {}, None)
        return contextlib.closing(io.BytesIO(self.answer.encode()))


class OutageAlarm(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        catalogue.render(self.root, permissions=False, config=sample_config())
        self.started, self.given = [], []

    def saved(self):
        return catalogue.read_env(self.root / 'beszel/.env')['HEARTBEAT_URL']

    def run_it(self, action, answers=(), problems=()):
        answers, problems = iter(answers), iter(problems)
        with patch.object(outage.base, 'ROOT', self.root), patch.object(outage.base, 'require_root'), \
                patch.object(outage.backup_manager, 'operation_lock', contextlib.nullcontext), \
                patch.object(outage.base, 'compose', side_effect=lambda *args: self.started.append(args[:3])), \
                patch.object(outage, 'ask', side_effect=lambda what, **options: next(answers)), \
                patch.object(outage, '_first_call', side_effect=lambda address: self.given.append(address) or next(problems, None)):
            return shown(outage._run, type('Arguments', (), {'action': action}))

    def test_beszel_calls_nobody_until_it_is_asked(self):
        env = catalogue.read_env(self.root / 'beszel/.env')
        self.assertEqual((env['HEARTBEAT_URL'], env['HEARTBEAT_METHOD'], env['HEARTBEAT_INTERVAL']), ('', 'GET', '60'))
        self.assertIn('HEARTBEAT_URL: ${HEARTBEAT_URL}', (self.root / 'beszel/compose.yaml').read_text())
        self.assertEqual(self.run_it(None), '  i The alarm from outside is off. Turn it on:\n\n    sudo mlsk outage-alarm setup\n')

    def test_setup_and_off(self):
        text = self.run_it('setup', ['', ])
        self.assertEqual((self.saved(), self.started, self.given), ('', [], []), 'Enter changes nothing')
        text = self.run_it('setup', [ADDRESS])
        self.assertIn("""ALARM FROM OUTSIDE
\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500

  When the server is off or has no internet, it cannot tell you. A free outside
  service can: the server calls it every minute, and when the calls stop, the
  service writes to you.

  1. Open https://healthchecks.io and make a free account.
  2. Add a check: period 5 minutes, grace time 5 minutes.
  3. Copy its ping URL.

  You will get an email when something is wrong.
  Want it in Telegram or another app too? Add it on their site, under
  Integrations.
""", text)
        self.assertTrue(text.endswith('  \u2713 The alarm is on. Turn it off: sudo mlsk outage-alarm off\n'), text)
        self.assertEqual((self.saved(), self.started), (ADDRESS, [('beszel', 'up', '-d')]))
        self.assertIn('  \u2713 The alarm from outside is on. Turn it off:\n\n    sudo mlsk outage-alarm off\n', self.run_it(None))
        self.assertIn('The alarm is on already. A new address replaces the old one.', self.run_it('setup', ['']))
        self.assertEqual(self.saved(), ADDRESS)
        self.assertEqual(self.run_it('off'), '  \u2713 The alarm is off\n  Pause or delete the check at the outside service too, or it writes to you.\n')
        self.assertEqual(self.saved(), '')
        self.assertEqual(self.run_it('off'), '  i The alarm was off already\n')

    def test_a_wrong_address_is_asked_again(self):
        text = self.run_it('setup', ['https://hc-ping.com/wrong', ADDRESS], ['The service does not know this address.'])
        self.assertIn('  \u2717 The service does not know this address. Copy the address again.\n', text)
        self.assertEqual((self.given, self.saved()), (['https://hc-ping.com/wrong', ADDRESS], ADDRESS))
        for value in ('hc-ping.com/x', 'http://hc-ping.com/x', 'https://hc-ping.com', 'https://hc-ping.com/a b'):
            self.assertIsNotNone(outage._address_problem(value), value)
        self.assertIsNone(outage._address_problem(ADDRESS))

    def test_the_first_call(self):
        for answer, reason in (('OK', None), ('', None), ('OK (not found)', 'The service does not know this address.'), (404, 'The service does not know this address.'),
                               (503, 'The service answered with HTTP 503.'), (None, 'The service does not answer.')):
            service = Service(answer)
            self.assertEqual(outage._first_call(ADDRESS, service), reason, answer)
            self.assertEqual(service.asked, [ADDRESS])

    def test_an_older_installation_says_so(self):
        path = self.root / 'beszel/compose.yaml'
        path.write_text('\n'.join(line for line in path.read_text().splitlines() if 'HEARTBEAT' not in line))
        with self.assertRaises(SystemExit):
            self.run_it('setup')
        self.assertEqual(self.started, [])

    def test_the_address_is_never_in_a_report(self):
        for line in (f'HEARTBEAT_URL="{ADDRESS}"', f'HEARTBEAT_URL: {ADDRESS}', f'calling {ADDRESS} now', '"HEARTBEAT_URL": "https://other.example/abc"'):
            cleaned = redact.redact_secrets(line)
            self.assertNotIn('1111', cleaned)
            self.assertNotIn('/abc', cleaned)


if __name__ == '__main__':
    unittest.main()
