"""Contract for the mlsk commands: every area registers its commands, `mlsk help` is built from them."""
import argparse
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import cli.main as cli_main
import cli.registry as registry


class CommandContract(unittest.TestCase):
    def test_every_area_file_is_loaded(self):
        files = {p.stem for p in (ROOT / "src/cli").glob("*.py")} - {"__init__", "base", "main", "registry"}
        self.assertEqual(set(cli_main.AREAS), files)

    def test_every_command_has_a_callable_handler(self):
        for c in registry.visible() + registry.internal():
            with self.subTest(command=c.name):
                self.assertTrue(callable(c.handler))
                self.assertRegex(c.name, r"^[a-z][a-z-]*$")

    def test_help_rows_name_their_own_command(self):
        for c in registry.visible():
            for section, order, usage, description in c.rows:
                with self.subTest(command=c.name, usage=usage):
                    self.assertIn(section, registry.SECTIONS)
                    words = usage.replace("sudo ", "", 1).split()
                    self.assertEqual(words[0], "mlsk")
                    self.assertEqual(words[1], c.name)
                    self.assertTrue(description.strip())

    def test_internal_commands_are_not_in_the_help(self):
        shown = " ".join(u for _, rows in registry.help_sections() for u, _ in rows)
        for c in registry.internal():
            self.assertNotRegex(shown, rf"mlsk {re.escape(c.name)}\b")

    def test_row_numbers_are_unique(self):
        numbers = [row[1] for c in registry.visible() for row in c.rows]
        self.assertEqual(len(numbers), len(set(numbers)), "two help rows have the same number")

    def test_the_parser_accepts_every_command(self):
        for c in registry.visible():
            with self.subTest(command=c.name):
                parser = argparse.ArgumentParser()
                if c.setup:
                    c.setup(parser)

    def test_registering_a_name_twice_is_refused(self):
        with self.assertRaises(RuntimeError):
            registry.command("doctor")(lambda a: None)

    def test_help_command_runs_without_settings(self):
        result = subprocess.run([sys.executable, str(ROOT / "src/labctl.py"), "help"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("EVERY DAY", result.stdout)


if __name__ == "__main__":
    unittest.main()
