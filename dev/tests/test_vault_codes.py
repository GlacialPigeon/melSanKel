"""The logins that melSanKel saves in Vaultwarden hold no two-factor code that nobody set up."""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import catalogue
import vault_sync
from _sample_config import sample_config

TEMPLATE = {'uris': [], 'username': 'jdoe', 'password': 'myp@ssword123', 'totp': vault_sync.SAMPLE_CODE}  # what the Bitwarden CLI answers


class Codes(unittest.TestCase):
    def save(self, items, collections=()):
        """Runs `_save` for What's Up Docker. Returns the new and the changed entries."""
        made, edited = [], []

        def cli(arguments, _env, **_options):
            answer = {('list', 'folders'): [{'id': 'f', 'name': 'melSanKel'}], ('list', 'items'): items, ('list', 'collections'): list(collections),
                      ('get', 'template', 'item'): {}, ('get', 'template', 'item.login'): dict(TEMPLATE)}.get(tuple(arguments), {})
            return types.SimpleNamespace(stdout=json.dumps(answer))
        with tempfile.TemporaryDirectory() as folder, patch.object(vault_sync, 'cli', cli), \
                patch.object(vault_sync, 'create', lambda _kind, item, _env: made.append(item)), patch.object(vault_sync, 'edit_item', lambda item, _env: edited.append(item)):
            root = Path(folder)
            catalogue.render(root, permissions=False, config=sample_config())
            app = {'slug': 'wud', 'name': "What's Up Docker", 'url': 'https://wud.example.com/'}
            vault_sync._save(root, [app], catalogue.read_env, {}, types.SimpleNamespace(note=lambda _text: None))
        return made, edited

    def test_a_new_login_has_no_code(self):
        made, _ = self.save([])
        self.assertEqual((made[0]['login']['username'], made[0]['login']['totp']), ('mlsk-admin', None))

    def test_in_the_collection_of_the_owners(self):
        there = [{'id': 'c', 'organizationId': 'o', 'externalId': 'melsankel-server'}]
        made, _ = self.save([], there)
        self.assertEqual((made[0]['organizationId'], made[0]['collectionIds']), ('o', ['c']))
        item = {'id': 'i', 'name': "What's Up Docker", 'folderId': None, 'collectionIds': ['c'], 'notes': vault_sync.REPOSITORY, 'login': {'username': 'x', 'password': 'y', 'totp': None}}
        self.assertEqual(self.save([item], there), ([], []), 'no second entry')

    def test_the_example_goes_and_a_real_code_stays(self):
        for code, edits in ((vault_sync.SAMPLE_CODE, 1), ('REALCODEREALCODE', 0), (None, 0)):
            item = {'id': 'i', 'name': "What's Up Docker", 'folderId': 'f', 'notes': 'https://github.com/GlacialPigeon/melSanKel',
                    'login': {'username': 'gregor', 'password': 'changed by a person', 'totp': code}}
            made, edited = self.save([item])
            self.assertEqual((made, len(edited)), ([], edits), code)
            if edits:
                self.assertEqual(edited[0]['login'], {'username': 'gregor', 'password': 'changed by a person', 'totp': None})


if __name__ == '__main__':
    unittest.main()
