"""Every app command that needs root is written with sudo wherever the owner reads it (found on an Ubuntu 26.04 VM)."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import cli.apps as cli_apps  # noqa: E402

NEEDS_ROOT = ("wizard", "apply", "deploy", "remove", "recover", "adopt")


class AppCommandsSudo(unittest.TestCase):
    def test_the_list_is_every_action_that_changes_something(self):
        self.assertEqual(set(cli_apps.ACTIONS) - set(NEEDS_ROOT), {"list", "inspect"})

    def test_help_and_hints_have_sudo(self):
        wrong = []
        pattern = re.compile(r"(?<!sudo )mlsk app (?:" + "|".join(NEEDS_ROOT) + r")\b")
        for path in sorted((ROOT / "src").rglob("*.py")):
            for number, line in enumerate(path.read_text().splitlines(), 1):
                # Names in comments and docstrings stand in backticks; everything else is shown to the owner.
                for found in pattern.finditer(line):
                    if line[max(0, found.start() - 1):found.start()] != "`":
                        wrong.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:100]}")
        self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()
