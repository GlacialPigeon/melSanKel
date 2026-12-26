"""The plugin loader: it finds files, checks the interface and stops with the file name and the reason."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import plugins

GOOD = '''
ID = "{id}"
LABEL = "Sample"
DOMAIN_EXAMPLE = "x.example.org"
TOKEN_LABEL = "token"
SITE = "https://example.org"
ORDER = {order}
def domain_ok(name): return name.endswith(".example.org")
def domain_help(): return ["help"]
def domain_prompt(): return "domain"
def domain_error(): return "bad"
def token_help(): return "help"
def npm_certificate_meta(token): return {{"t": token}}
def redact(text): return text
'''


class LoaderTests(unittest.TestCase):
    def folder(self, **files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, text in files.items():
            (Path(tmp.name) / name).write_text(text)
        return Path(tmp.name)

    def test_loads_in_order_then_by_name(self):
        folder = self.folder(**{"b.py": GOOD.format(id="b", order=1), "a.py": GOOD.format(id="a", order=2),
                                "c.py": GOOD.format(id="c", order=1)})
        self.assertEqual([m.ID for m in plugins.load("providers", folder)], ["b", "c", "a"])

    def test_files_starting_with_underscore_are_not_plugins(self):
        folder = self.folder(**{"_helper.py": "raise RuntimeError('not a plugin')", "a.py": GOOD.format(id="a", order=1)})
        self.assertEqual([m.ID for m in plugins.load("providers", folder)], ["a"])

    def test_missing_folder_gives_no_plugins(self):
        self.assertEqual(plugins.load("providers", Path("/nonexistent/folder")), [])

    def test_missing_name_names_file_and_name(self):
        folder = self.folder(**{"broken.py": GOOD.format(id="x", order=1).replace('def domain_error(): return "bad"', "")})
        with self.assertRaises(plugins.PluginError) as caught:
            plugins.load("providers", folder)
        self.assertIn("broken.py", str(caught.exception))
        self.assertIn("'domain_error'", str(caught.exception))

    def test_wrong_type_is_refused(self):
        folder = self.folder(**{"broken.py": GOOD.format(id="x", order=1).replace('LABEL = "Sample"', "LABEL = 5")})
        with self.assertRaisesRegex(plugins.PluginError, "LABEL.*non-empty str"):
            plugins.load("providers", folder)

    def test_function_name_that_is_not_callable_is_refused(self):
        folder = self.folder(**{"broken.py": GOOD.format(id="x", order=1).replace('def domain_error(): return "bad"', "domain_error = 3")})
        with self.assertRaisesRegex(plugins.PluginError, "domain_error.*function"):
            plugins.load("providers", folder)

    def test_error_while_importing_is_reported_with_the_file(self):
        folder = self.folder(**{"broken.py": "import does_not_exist_anywhere"})
        with self.assertRaises(plugins.PluginError) as caught:
            plugins.load("providers", folder)
        self.assertIn("broken.py", str(caught.exception))
        self.assertIn("ModuleNotFoundError", str(caught.exception))

    def test_same_id_twice_is_refused(self):
        folder = self.folder(**{"a.py": GOOD.format(id="same", order=1), "b.py": GOOD.format(id="same", order=1)})
        with self.assertRaisesRegex(plugins.PluginError, "'same' is already used"):
            plugins.load("providers", folder)

    def test_unknown_kind_is_refused(self):
        with self.assertRaisesRegex(plugins.PluginError, "unknown plugin kind"):
            plugins.load("nothing")

    def test_get_unknown_id_lists_the_available_ones(self):
        with self.assertRaisesRegex(plugins.PluginError, "available: .*duckdns"):
            plugins.get("providers", "nope")

    def test_real_provider_is_found(self):
        self.assertEqual(plugins.get("providers", "duckdns").LABEL, "DuckDNS")


if __name__ == "__main__":
    unittest.main()
