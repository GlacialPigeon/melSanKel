"""Rotation of melSanKel's own logs (7.6)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import events  # noqa: E402
import log_rotation as rot  # noqa: E402


def write(path, text, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.chmod(path, mode)


class Rotation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.log = self.dir / 'operations.log'

    def tearDown(self):
        self.temp.cleanup()

    def test_small_file_is_left_alone(self):
        write(self.log, 'x' * 10)
        self.assertFalse(rot.rotate(self.log, limit=100))
        self.assertTrue(self.log.exists())
        self.assertFalse((self.dir / 'operations.log.1').exists())

    def test_big_file_moves_to_dot_one(self):
        write(self.log, 'a' * 200, 0o644)
        self.assertTrue(rot.rotate(self.log, limit=100))
        self.assertFalse(self.log.exists())
        self.assertEqual((self.dir / 'operations.log.1').read_text(), 'a' * 200)
        self.assertEqual((self.dir / 'operations.log.1').stat().st_mode & 0o777, 0o600)

    def test_copies_move_up_and_the_oldest_goes(self):
        for name, text in (('operations.log.1', 'one'), ('operations.log.2', 'two'), ('operations.log.3', 'three')):
            write(self.dir / name, text)
        write(self.log, 'n' * 200)
        rot.rotate(self.log, limit=100)
        self.assertEqual((self.dir / 'operations.log.1').read_text(), 'n' * 200)
        self.assertEqual((self.dir / 'operations.log.2').read_text(), 'one')
        self.assertEqual((self.dir / 'operations.log.3').read_text(), 'two')
        self.assertFalse((self.dir / 'operations.log.4').exists())

    def test_a_missing_file_and_a_directory_are_ignored(self):
        self.assertFalse(rot.rotate(self.dir / 'none.log', limit=1))
        (self.dir / 'folder.log').mkdir()
        self.assertFalse(rot.rotate(self.dir / 'folder.log', limit=0))

    def test_a_symbolic_link_is_never_followed(self):
        target = self.dir / 'target'
        write(target, 'x' * 500)
        self.log.symlink_to(target)
        self.assertFalse(rot.rotate(self.log, limit=10))
        self.assertTrue(target.exists())
        self.assertTrue(self.log.is_symlink())

    def test_a_link_in_the_place_of_a_copy_is_replaced_not_followed(self):
        target = self.dir / 'target'
        write(target, 'precious')
        (self.dir / 'operations.log.1').symlink_to(target)
        write(self.log, 'n' * 200)
        self.assertTrue(rot.rotate(self.log, limit=100, keep=3))
        self.assertEqual(target.read_text(), 'precious')
        self.assertEqual((self.dir / 'operations.log.1').read_text(), 'n' * 200)

    def test_rotate_all_covers_the_operations_log_and_the_clone_logs(self):
        root, clone = self.dir / 'stacks', self.dir / 'clone'
        big = 'x' * 200
        write(root / '_lab/operations.log', big)
        write(clone / events.EVENTS_NAME, big)
        write(clone / events.DETAILS_NAME, 'small')
        done = rot.rotate_all(root, clone, limit=100)
        self.assertEqual(sorted(p.name for p in done), sorted(['operations.log', events.EVENTS_NAME]))
        self.assertTrue((clone / events.DETAILS_NAME).exists())

    def test_without_a_clone_only_the_logs_of_the_server_are_looked_at(self):
        self.assertEqual([p.name for p in rot.melsankel_logs(self.dir)], ['operations.log', 'unexpected.log'])

    def test_reset_also_removes_the_rotated_copies(self):
        write(self.dir / (events.EVENTS_NAME + '.1'), 'x')
        write(self.dir / (events.DETAILS_NAME + '.2'), 'x')
        names = [p.name for p in events.local_artifacts(self.dir)]
        self.assertIn(events.EVENTS_NAME + '.1', names)
        self.assertIn(events.DETAILS_NAME + '.2', names)

    def test_the_host_checks_call_the_rotation(self):
        self.assertIn('log_rotation.rotate_all', (ROOT / 'src/cli/watching.py').read_text())


if __name__ == '__main__':
    unittest.main()
