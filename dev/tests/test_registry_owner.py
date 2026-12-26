"""Writing the register keeps the owner and the mode of the file (a deploy with sudo must not lock the user out)."""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'src'))

import app_registry  # noqa: E402


class Owner(unittest.TestCase):
    @unittest.skipUnless(os.geteuid() == 0, 'needs root to give a file to another user')
    def test_the_owner_and_the_mode_stay(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'apps.json'
            path.write_text('[]')
            os.chown(path, 12345, 12345)
            path.chmod(0o600)
            app_registry._atomic_json(path, [{'slug': 'x'}])
            info = path.stat()
            self.assertEqual((info.st_uid, info.st_gid), (12345, 12345))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertIn('"x"', path.read_text())

    def test_a_new_file_is_private(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'user-apps.json'
            app_registry._atomic_json(path, [])
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


if __name__ == '__main__':
    unittest.main()
