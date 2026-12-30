"""Step 3 reads the route and the key expiry back: the choice of the owner alone is not trusted."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import interaction  # noqa: E402
import tailscale_step  # noqa: E402

HOST, ADDRESS = 'lab-server', '192.0.2.20'
YES, NO = (True, True), (False, False)


def answer(state='Running', routes=(ADDRESS + '/32',), expiry=None, name=None):
    me = {'PrimaryRoutes': list(routes)} if routes else {}
    if name is not None:
        me['DNSName'] = name
    if expiry:
        me['KeyExpiry'] = expiry
    return json.dumps({'BackendState': state, 'Self': me})


class Read(unittest.TestCase):
    def state(self, text, code=0):
        run = lambda *a, **k: subprocess.CompletedProcess(a, code, text, '')  # noqa: E731
        return tailscale_step.read(ADDRESS, run)

    def test_every_combination(self):
        date = '2027-06-01T10:00:00Z'
        self.assertEqual(self.state(answer()), (True, True))
        self.assertEqual(self.state(answer(expiry=date)), (True, False))
        self.assertEqual(self.state(answer(routes=())), (False, True))
        self.assertEqual(self.state(answer(routes=(), expiry=date)), (False, False))

    def test_another_route_is_not_this_one(self):
        self.assertEqual(self.state(answer(routes=('192.0.2.2/32', '192.0.2.0/24'))), (False, True))

    def test_no_answer_is_not_a_missing_setting(self):
        for text, code in ((answer(state='NeedsLogin'), 0), ('', 0), ('[]', 0), ('no json', 0), (answer(), 1)):
            self.assertIsNone(self.state(text, code), text)

        def missing(*_args, **_kwargs):
            raise FileNotFoundError('tailscale')
        self.assertIsNone(tailscale_step.read(ADDRESS, missing))


class Name(unittest.TestCase):
    def listed(self, text, code=0):
        return tailscale_step.listed_as(HOST, lambda *a, **k: subprocess.CompletedProcess(a, code, text, ''))

    def test_the_name_in_the_admin_console(self):
        self.assertEqual(self.listed(answer(name=HOST + '.example.ts.net.')), HOST)
        self.assertEqual(self.listed(answer(name=HOST + '-1.example.ts.net.')), HOST + '-1')

    def test_the_host_name_when_tailscale_does_not_say(self):
        for text in (answer(), answer(name=''), answer(state='NeedsLogin', name='x.example.ts.net.'), ''):
            self.assertEqual(self.listed(text), HOST, text)


class Settings(unittest.TestCase):
    def run_step(self, states, answers=(), name=HOST):
        """`states`: what Tailscale says, one per look; the last one stays."""
        states, said, screen = list(states), iter(answers), io.StringIO()

        def reader(_address):
            return states.pop(0) if len(states) > 1 else states[0]

        def typed(prompt=''):
            try:
                value = next(said)
            except StopIteration:
                raise EOFError from None
            print(prompt + value)
            return value
        paused = False
        with patch('builtins.input', typed), contextlib.redirect_stdout(screen):
            try:
                tailscale_step.settings(HOST, ADDRESS, reader=reader, namer=lambda _host: name, sleep=lambda _s: None)
            except interaction.Paused:
                paused = True
        return screen.getvalue(), paused

    def test_approved(self):
        text, paused = self.run_step([NO, YES], ['1'])
        self.assertFalse(paused)
        self.assertIn('Two settings are left', text)
        self.assertIn('[1] Done, check it', text)
        self.assertIn(f'Route {ADDRESS}/32 is on', text)
        self.assertIn('Key expiry is off', text)
        self.assertNotIn('still', text)

    def test_the_choice_alone_does_not_go_on(self):
        text, paused = self.run_step([NO], ['1', '1', '1'])
        self.assertTrue(paused)          # the input ended, the step never did
        self.assertEqual(text.count('is still off'), 3)
        self.assertEqual(text.count('Key expiry is still on'), 3)
        self.assertIn('[1] Check again', text)
        self.assertNotIn('Continue without', text)

    def test_only_what_is_missing_is_named(self):
        text, _ = self.run_step([(True, False)], ['1', '2'])
        self.assertIn(f'Route {ADDRESS}/32 is on', text)
        self.assertIn('Key expiry is still on', text)
        text, _ = self.run_step([(False, True)], ['1', '2'])
        self.assertIn(f'Route {ADDRESS}/32 is still off', text)
        self.assertIn('Key expiry is off', text)

    def test_nobody_is_told_to_remove_a_device(self):
        text, _ = self.run_step([NO], ['1', '2'], name=HOST + '-1')
        self.assertIn(f'Find {HOST}-1, click the three dots', text)
        self.assertNotIn('remove', text)
        self.assertNotIn('older', text)

    def test_fixed_after_the_first_check(self):
        looks = 1 + 1 + tailscale_step.WAIT // tailscale_step.PAUSE
        text, paused = self.run_step([NO] * looks + [YES], ['1', '1'])
        self.assertFalse(paused)
        self.assertEqual(text.count('is still off'), 1)
        self.assertEqual(text.count('Key expiry is off'), 1)

    def test_a_setting_that_arrives_late_is_waited_for(self):
        text, paused = self.run_step([NO, NO, NO, (True, False), YES], ['1'])
        self.assertFalse(paused)
        self.assertNotIn('still', text)

    def test_already_set_asks_nothing(self):
        text, paused = self.run_step([YES])
        self.assertFalse(paused)
        self.assertNotIn('[1]', text)
        self.assertIn('Key expiry is off', text)

    def test_no_answer_says_so_and_waits(self):
        text, paused = self.run_step([None], ['1', '2'])
        self.assertTrue(paused)
        self.assertIn('Tailscale does not answer', text)
        self.assertNotIn('still off', text)

    def test_pause(self):
        self.assertTrue(self.run_step([NO], ['2'])[1])


class Login(unittest.TestCase):
    def login(self, text, code=0):
        class Process:
            stdout = io.StringIO(text)

            def wait(self):
                return code
        screen, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(screen), contextlib.redirect_stderr(errors):
            result = tailscale_step.login(lambda *_a, **_k: Process())
        return result, screen.getvalue(), errors.getvalue()

    def test_only_the_address(self):
        code, text, _ = self.login('\nTo authenticate, visit:\n\n\thttps://login.tailscale.com/a/0123\n\nSuccess.\nSome peers are advertising routes but --accept-routes is false\n')
        self.assertEqual(code, 0)
        self.assertNotIn('To authenticate', text)
        self.assertIn('  Open this address in your browser and sign in:\n\n    https://login.tailscale.com/a/0123\n\n', text)
        self.assertNotIn('advertising routes', text)
        self.assertEqual((text.count('Success'), text.count('Signed in to Tailscale')), (0, 1))
        self.assertNotIn('\n\n\n', text)

    def test_an_approval_by_an_admin_keeps_its_words(self):
        _, text, _ = self.login('To approve your machine, visit (as admin):\n\n\thttps://login.tailscale.com/admin\n\nSuccess.\n')
        self.assertIn('To approve your machine', text)
        self.assertNotIn('Open this address', text)

    def test_a_failure_is_shown(self):
        code, text, errors = self.login('backend error: invalid key\n', 1)
        self.assertEqual(code, 1)
        self.assertIn('invalid key', text)
        self.assertNotIn('Signed in', text)
        self.assertIn('did not accept the sign-in', errors)


if __name__ == '__main__':
    unittest.main()
