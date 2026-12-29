"""Step 5 explains Split DNS and goes on only when Tailscale really sends the domain to this server."""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'dev/tests'))
import interaction  # noqa: E402
import split_dns  # noqa: E402

GOOD = 'Split DNS Routes:\n  - lab.duckdns.org  -> 192.0.2.20\n'
OTHER = 'Split DNS Routes:\n  - lab.duckdns.org  -> 192.0.2.99\n'
EMPTY = 'Split DNS Routes:\n  (no split DNS routes configured: none)\n'


# The real output on a Raspberry Pi before and after the owner saved the setting (names and addresses replaced).
REAL = '''=== 'Use Tailscale DNS' status ===

Tailscale DNS: disabled.

=== MagicDNS configuration ===

Resolvers (in preference order):
  (no resolvers configured, system default will be used: see 'System DNS configuration' below)

Split DNS Routes:
%s  - ts.net.                        -> 192.0.2.53
  - ts.net.                        -> 2001:db8::53

Search Domains:
  - example.ts.net

=== System DNS configuration ===

  (failed to read system DNS configuration: Access denied: dns-osconfig dump access denied)
'''
ROUTE = '  - lab.duckdns.org                -> %s\n'


NEEDED = split_dns.needed


class Minutes(unittest.TestCase):
    def test_one_minute_is_one(self):
        import watch
        self.assertEqual([watch.minutes_ago(n) for n in (0.2, 1, 5.4)], ['just now', 'just now', '5 min ago'])


class RealOutput(unittest.TestCase):
    def state(self, *servers):
        return split_dns.split_dns_state(REAL % ''.join(ROUTE % ip for ip in servers), 'lab.duckdns.org', '192.0.2.20')

    def test_before_and_after(self):
        self.assertEqual((self.state(), self.state('192.0.2.20'), self.state('192.0.2.99')), ('wrong', 'ok', 'wrong'))

    def test_a_longer_address_is_another_server(self):
        self.assertEqual(self.state('192.0.2.201'), 'wrong')

    def test_every_nameserver_has_a_line_of_its_own(self):
        self.assertEqual(self.state('192.0.2.99', '192.0.2.20'), 'ok')


class Step(unittest.TestCase):
    def setUp(self):
        needed = patch.object(split_dns, 'needed', lambda *_: True)
        needed.start()
        self.addCleanup(needed.stop)

    def go(self, outputs, answers=(), what=None):
        """`outputs`: what `tailscale dns status` says, one per call; the last one stays."""
        left, answers = list(outputs), list(answers)

        def run(*_args, **_kwargs):
            text = left.pop(0) if len(left) > 1 else left[0]
            if isinstance(text, Exception):
                raise text
            return subprocess.CompletedProcess([], 0 if text else 1, text or '', '')

        def answer(_prompt):
            if not answers:
                raise EOFError
            return answers.pop(0)
        with patch.object(split_dns.subprocess, 'run', run), patch('builtins.input', answer), patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(io.StringIO()) as out:
            (what or split_dns.step)('lab.duckdns.org', '192.0.2.20', sleep=lambda _s: None)
        self.assertEqual(answers, [], 'every answer was asked for')
        return out.getvalue()

    def test_set_up_already_asks_nothing(self):
        text = self.go([GOOD])
        self.assertEqual(text.strip(), '✓ Split DNS sends lab.duckdns.org to 192.0.2.20')

    def test_what_to_enter(self):
        text = self.go([EMPTY, GOOD], ['1'])
        self.assertIn('    https://login.tailscale.com/admin/dns\n', text)
        self.assertIn('    Nameserver          192.0.2.20\n    Restrict to domain  turn it on and enter lab.duckdns.org\n', text)
        self.assertIn('[1] Done, check it\n  [2] Pause installation\n', text)
        # On which device Tailscale is installed and how is up to the owner; phones and family follow at the end.
        for word in ('accept-routes', 'phone', 'family', 'Linux'):
            self.assertNotIn(word, text)

    def test_a_setting_that_arrives_late_needs_no_second_question(self):
        text = self.go([EMPTY, EMPTY, EMPTY, GOOD], ['1'])
        self.assertIn('✓ Split DNS sends', text)
        self.assertNotIn('Check again', text)

    def test_missing_or_wrong_checks_again(self):
        for bad in (EMPTY, OTHER):
            text = self.go([bad] * 12 + [GOOD], ['1', '1'])
            self.assertEqual(text.count('✗ Split DNS does not send lab.duckdns.org to 192.0.2.20 yet'), 1)
            self.assertIn('[1] Check again\n  [2] Pause installation\n', text)
            self.assertIn('✓ Split DNS sends', text)

    def test_there_is_no_way_around_it(self):
        with self.assertRaises(interaction.Paused):
            self.go([EMPTY], ['1', '1', '1'])
        self.assertNotIn('Continue without', (ROOT / 'src/split_dns.py').read_text())

    def test_pause(self):
        for answers in (['2'], ['1', '2'], []):
            with self.assertRaises(interaction.Paused):
                self.go([EMPTY], answers)

    def test_what_cannot_be_told_does_not_stop(self):
        for output in ('', 'something else', OSError('no tailscale')):
            self.assertIn('could not be checked', self.go([output], ['1']))

    def test_later_in_a_network_that_hides_the_address(self):
        text = self.go([EMPTY, GOOD], ['1'], split_dns.guide)
        self.assertTrue(text.lstrip().startswith('NAMESERVER IN TAILSCALE\n'), text)
        self.assertIn('  Some routers hide addresses of a home network. This nameserver helps there.\n', text)
        self.assertIn('    Nameserver          192.0.2.20\n    Restrict to domain  turn it on and enter lab.duckdns.org\n', text)
        self.assertIn('[1] Done, check it\n  [2] Cancel\n', text)
        self.assertIn('✓ Split DNS sends lab.duckdns.org to 192.0.2.20', text)
        self.assertNotIn('[1]', self.go([GOOD], (), split_dns.guide), 'it is set already')
        for answers in (['2'], ['1', '2'], []):
            text = self.go([OTHER], answers, split_dns.guide)
            self.assertNotIn('Pause', text)
            self.assertNotIn('paused', text)
        self.assertIn('could not be checked', self.go([''], ['1'], split_dns.guide))

    def test_the_command_needs_tailscale(self):
        import cli.access as command
        import setup_config
        from _sample_config import sample_config
        for outside, shown in (('tailscale', 1), ('none', 0)):
            seen, out = [], io.StringIO()
            config = sample_config()
            config['access'] = {'outside': outside}
            with patch.object(setup_config, 'load', lambda: config), patch.object(split_dns, 'guide', lambda *given: seen.append(given)), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    command.show_nameserver()
                except SystemExit:
                    self.assertIn('mlsk access', out.getvalue())
            self.assertEqual(len(seen), shown, outside)

    def test_the_step_says_that_nothing_is_needed(self):
        with patch.object(split_dns, 'needed', lambda *_: False):
            text = self.go([EMPTY])
        self.assertEqual(text, '  ✓ Your devices find the services by name, no nameserver is needed\n    If they do not open in some other Wi-Fi: mlsk access dns\n')

    def test_it_is_left_out_when_the_domain_leads_here_by_itself(self):
        for answer, needed in (({'192.0.2.20'}, False), ({'192.0.2.99'}, True), (set(), True), (None, True)):
            self.assertEqual(NEEDED('lab.duckdns.org', '192.0.2.20', lambda _server, _name: answer), needed, answer)


if __name__ == '__main__':
    unittest.main()
