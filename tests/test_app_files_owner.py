"""The app lists in `_lab` belong to the owner of that folder, also when sudo writes them (found on an Ubuntu 26.04 VM).

The owner runs `mlsk app list`, `mlsk start` and `mlsk stop` without sudo. When only root could read the files, the list
ended in `Permission denied`, and a stop would have saved a list of running applications without all the others.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]

import app_intent  # noqa: E402
import app_engine  # noqa: E402
import app_registry  # noqa: E402
import test_app_engine as engine_test  # noqa: E402

OWNER = 12345


class AppFilesOwner(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "_lab").mkdir()

    @unittest.skipUnless(os.geteuid() == 0, "only root can write a file for another user")
    def test_a_file_written_with_sudo_belongs_to_the_owner_of_the_folder(self):
        lab = self.root / "_lab"
        os.chown(lab, OWNER, OWNER)
        registry, intent = lab / app_registry.USER_FILE, lab / app_intent.FILE
        for _ in ("new", "existing"):
            app_registry._atomic_json(registry, [])
            app_intent.set_running(self.root, "one", True)
            for path in (registry, intent):
                info = path.stat()
                self.assertEqual((info.st_uid, info.st_gid, info.st_mode & 0o777), (OWNER, OWNER, 0o600), path.name)
        # A file that an earlier version left to root is repaired by the next write.
        for path in (registry, intent):
            os.chown(path, 0, 0)
        app_registry._atomic_json(registry, [])
        app_intent.set_running(self.root, "two", True)
        self.assertEqual({registry.stat().st_uid, intent.stat().st_uid}, {OWNER})

    def test_an_unreadable_list_is_never_replaced_by_a_shorter_one(self):
        app_intent.set_running(self.root, "one", True)
        app_intent.set_running(self.root, "two", True)
        with patch.object(Path, "read_text", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(PermissionError):
                app_intent.set_running(self.root, "two", False)
            self.assertFalse(app_intent.wanted(self.root, "one"))  # reading alone never fails
        self.assertEqual(json.loads((self.root / "_lab" / app_intent.FILE).read_text()), {"one": True, "two": True})


class MonitorOwner(engine_test.Base):
    @unittest.skipUnless(os.geteuid() == 0, "only root can write a file for another user")
    def test_the_monitor_file_belongs_to_the_owner_of_its_folder(self):
        # `mlsk stop NAME` without sudo reads and writes this file, after the containers are stopped.
        os.chown(self.monitor_file().parent, OWNER, OWNER)
        self.prepare()
        app_engine.deploy(self.root, "demo", self.host)
        info = self.monitor_file().stat()
        self.assertEqual((info.st_uid, info.st_gid, info.st_mode & 0o777), (OWNER, OWNER, 0o640))


if __name__ == "__main__":
    unittest.main()
