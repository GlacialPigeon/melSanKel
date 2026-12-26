"""The application wizard asks for sudo before its questions, not after them."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'src'))

from cli import apps  # noqa: E402


class WizardNeedsSudo(unittest.TestCase):
    def test_a_normal_user_is_stopped_before_the_first_question(self):
        asked = []
        with mock.patch.object(os, 'geteuid', return_value=1000), \
                mock.patch('app_wizard.collect', side_effect=lambda: asked.append(1)):
            with self.assertRaises(SystemExit) as stop:
                apps._wizard(None)
        self.assertEqual(stop.exception.code, 1)
        self.assertEqual(asked, [])


if __name__ == '__main__':
    unittest.main()
