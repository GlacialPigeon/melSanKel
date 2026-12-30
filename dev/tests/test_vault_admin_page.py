"""The admin page of Vaultwarden, on only while melSanKel needs it (mlsk people remove and delete)."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import vault_admin
import cli.base as base
import cli.vault as vault


class Requests(unittest.TestCase):
    def test_every_action(self):
        sent = []

        def opener(request, **_):
            sent.append((request.get_method(), request.full_url, request.data, request.get_header('Content-type')))
            return contextlib.closing(io.BytesIO(json.dumps([{'id': 'U1', 'email': 'Bor@example.com'}]).encode()))
        page = vault_admin.Page('https://vault.example.com', 'to+ken', opener)
        account = page.account(None, 'gone', 'bor@example.com')
        self.assertIsNone(page.account('nobody@example.com'))
        for action in (page.lock, page.unlock, page.delete):
            action(account)
        self.assertEqual(sent[0], ('POST', 'https://vault.example.com/admin', b'token=to%2Bken', 'application/x-www-form-urlencoded'))
        self.assertEqual([item[1].rsplit('/', 1)[1] for item in sent[-3:]], ['disable', 'enable', 'delete'])
        self.assertEqual({(item[0], item[3]) for item in sent[-3:]}, {('POST', 'application/json')})


class Window(unittest.TestCase):
    def test_it_is_off_again_also_after_a_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / '_lab').mkdir()
            settings = []

            def apply(values):
                settings.append((values['ADMIN_TOKEN'], (Path(folder) / vault_admin.ADMIN_WINDOW).exists()))
            with patch.object(base, 'ROOT', Path(folder)), patch.object(vault, '_vault_apply', apply), patch.object(vault, '_vault_ready', lambda: None), \
                    patch.object(vault, '_vault_hash', lambda token: 'hash'), patch.object(vault_admin, 'Page', lambda *_: 'page'):
                with self.assertRaises(ValueError), vault.admin_page('https://vault.example.com') as page:
                    self.assertEqual(page, 'page')
                    raise ValueError
            self.assertEqual(settings, [('hash', True), ('', True)], 'the end is saved before it opens')
            self.assertFalse((Path(folder) / vault_admin.ADMIN_WINDOW).exists())


if __name__ == '__main__':
    unittest.main()
