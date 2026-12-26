"""`mlsk vault push`: the apps on phones hear of a change at once."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import catalogue
import vault_push
from _sample_config import sample_config
from cli import vault
from test_output_rules import shown

ID, KEY = '1234abcd-12ab-34cd-56ef-1234567890ab', 'PrivateKey1234567890'


class Bitwarden:
    """Its two regions: `known` is the one that has the ID and the key; a number is an HTTP error of every region."""
    def __init__(self, known):
        self.known, self.asked = known, []

    def open(self, request, timeout):
        form = dict(urllib.parse.parse_qsl(request.data.decode()))
        self.asked.append((request.full_url, form['client_id'], form['client_secret'], form['scope']))
        if self.known is None:
            raise OSError('unreachable')
        if self.known in request.full_url if isinstance(self.known, str) else False:
            return contextlib.closing(io.BytesIO(json.dumps({'access_token': 'x', 'expires_in': 3600}).encode()))
        raise urllib.error.HTTPError(request.full_url, self.known if isinstance(self.known, int) else 400, 'x', {}, None)


class Region(unittest.TestCase):
    def test_the_region_is_found_and_not_asked(self):
        for known, relay, calls in (('bitwarden.com', 'https://push.bitwarden.com', 1), ('bitwarden.eu', 'https://api.bitwarden.eu', 2)):
            server = Bitwarden(known)
            found = vault_push.settings(ID, KEY, server)
            self.assertEqual((found['PUSH_ENABLED'], found['PUSH_RELAY_URI'], found['PUSH_INSTALLATION_ID'], found['PUSH_INSTALLATION_KEY']), ('true', relay, ID, KEY))
            self.assertIn(known, found['PUSH_IDENTITY_URI'])
            self.assertEqual(len(server.asked), calls)
            self.assertEqual(server.asked[0], ('https://identity.bitwarden.com/connect/token', 'installation.' + ID, KEY, 'api.push'))

    def test_the_reason_never_holds_the_key(self):
        for known, reason in (('nobody', 'does not know this ID'), (503, 'HTTP 503'), (None, 'does not answer')):
            with self.assertRaises(vault_push.PushError) as caught:
                vault_push.settings(ID, KEY, Bitwarden(known))
            self.assertIn(reason, str(caught.exception))
            self.assertNotIn(KEY, str(caught.exception))

    def test_the_form_of_the_id(self):
        self.assertIsNone(vault_push.id_problem(ID))
        for value in ('1234', ID + 'x', 'installation.' + ID):
            self.assertIsNotNone(vault_push.id_problem(value))


class Command(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        catalogue.render(self.root, permissions=False, config=sample_config())
        self.steps, self.code, self.running = [], 0, True

    def saved(self):
        return catalogue.read_env(self.root / 'vaultwarden/.env')

    def go(self, state=None, answers=(), found=()):
        answers, found = iter(answers), iter(found)

        def settings(identifier, key):
            result = next(found)
            if isinstance(result, Exception):
                raise result
            return result

        def guarded():
            try:
                vault._run_vault(type('Arguments', (), {'action': 'push', 'state': state, 'minutes': None}))
            except SystemExit as stop:
                self.code = stop.code
        with patch.object(vault.base, 'ROOT', self.root), patch.object(vault.base, 'require_root'), patch.object(vault.services, 'is_running', side_effect=lambda slug: self.running), \
                patch.object(vault.base, 'compose', side_effect=lambda *a, **k: self.steps.append(a[:3])), patch.object(vault, '_vault_ready'), \
                patch.object(vault, 'ask', side_effect=lambda what, **k: next(answers)), patch.object(vault_push, 'settings', side_effect=settings):
            return shown(guarded)

    def test_nothing_is_sent_until_it_is_turned_on(self):
        env = self.saved()
        self.assertEqual({key: env[key] for key in vault_push.OFF}, vault_push.OFF)
        self.assertIn('PUSH_INSTALLATION_KEY: ${PUSH_INSTALLATION_KEY}', (self.root / 'vaultwarden/compose.yaml').read_text())
        self.assertIn('VAULTWARDEN ON PHONES', self.go(answers=['']))
        self.assertEqual((self.saved(), self.steps), (env, []), 'Enter changes nothing')
        self.assertEqual(self.go('off'), '  i It was off already\n')

    def test_on_and_off(self):
        on = {**vault_push.OFF, 'PUSH_ENABLED': 'true', 'PUSH_INSTALLATION_ID': ID, 'PUSH_INSTALLATION_KEY': KEY}
        text = self.go(answers=[ID, 'wrong', ID, KEY], found=[vault_push.PushError(vault_push.UNKNOWN), on])
        self.assertIn('  \u2717 Bitwarden does not know this ID with this key. Copy both again.\n', text)
        self.assertTrue(text.endswith('  \u2713 Phones are told about changes. Turn it off: sudo mlsk vault push off\n'
                                      '  On every phone, log out of the Bitwarden app and log in again.\n'), text)
        self.assertNotIn(KEY, text)
        self.assertEqual((self.saved()['PUSH_INSTALLATION_KEY'], self.steps), (KEY, [('vaultwarden', 'up', '-d')]))
        self.assertIn('It is on already. A new ID and key replace the old ones.', self.go(answers=['']))
        self.running = False
        self.assertEqual(self.go('off'), '  \u2713 Phones are no longer told about changes\n')
        self.assertEqual((self.saved()['PUSH_ENABLED'], self.saved()['PUSH_INSTALLATION_KEY'], len(self.steps)), ('false', '', 1), 'a stopped service stays stopped')

    def test_a_wrong_word(self):
        self.assertIn('Use one of:', self.go('on'))
        self.assertEqual(self.code, 1)


if __name__ == '__main__':
    unittest.main()
