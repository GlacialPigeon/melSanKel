"""Phase 3: the same-disk warning of the local backups, the early clean-host check, the channel note, the answer for little space."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import answers
import backup_inventory
import host_checks
import setup_config as s


def identity(source):
    return {"target": "/", "source": source, "fstype": "ext4", "uuid": ""}


class SameDisk(unittest.TestCase):
    parent = staticmethod(lambda device: {"/dev/sda1": "/dev/sda", "/dev/sda2": "/dev/sda", "/dev/sdb1": "/dev/sdb"}.get(device, device))

    def test_same_partition(self):
        self.assertTrue(backup_inventory.same_disk(identity("/dev/sda2"), identity("/dev/sda2"), self.parent))

    def test_two_partitions_of_one_disk(self):
        self.assertTrue(backup_inventory.same_disk(identity("/dev/sda1"), identity("/dev/sda2"), self.parent))

    def test_another_disk(self):
        self.assertFalse(backup_inventory.same_disk(identity("/dev/sda2"), identity("/dev/sdb1"), self.parent))

    def test_unknown_source_is_not_a_warning(self):
        self.assertFalse(backup_inventory.same_disk(identity(""), identity("/dev/sda2"), self.parent))

    def test_btrfs_subvolume_suffix_is_ignored(self):
        self.assertTrue(backup_inventory.same_disk(identity("/dev/sda2[/@]"), identity("/dev/sda2[/@home]"), self.parent))


class EarlyCheck(unittest.TestCase):
    def test_a_conflict_stops_with_the_removal_command(self):
        problem = host_checks.clean_system_message([("conflict", "docker.io")])
        with mock.patch.object(host_checks, "early_check", return_value=problem):
            with self.assertRaises(RuntimeError) as error:
                s._require_clean_host()
        self.assertIn("conflicts with Docker CE", str(error.exception))
        self.assertEqual(error.exception.commands, ["sudo apt-get purge docker.io"])

    def test_a_clean_host_goes_on(self):
        with mock.patch.object(host_checks, "early_check", return_value=None):
            s._require_clean_host()

    def test_it_runs_before_the_questions(self):
        source = (Path(__file__).resolve().parents[2] / "src/setup_config.py").read_text()
        body = source[source.index("def _setup_once"):]
        self.assertLess(body.index("_require_clean_host()"), body.index("progress=_InitialSetupProgress"))


class ChannelNote(unittest.TestCase):
    def test_both_is_recommended_and_the_single_channels_say_why(self):
        import contextlib
        import io
        self.assertEqual(s.NOTIFICATION_VALUES[s.NOTIFICATION_RECOMMENDED - 1], "both")
        out = io.StringIO()
        with mock.patch("builtins.input", return_value="3"), contextlib.redirect_stdout(out):
            s._menu(s.NOTIFICATION_LABELS, s.NOTIFICATION_QUESTION, s.NOTIFICATION_NOTES, s.NOTIFICATION_RECOMMENDED)
        lines = out.getvalue().splitlines()
        self.assertEqual([line for line in lines if "recommended" in line], ["  [3] ntfy and Telegram (recommended)"])
        self.assertIn("needs Cloudflare or Tailscale", s.NOTIFICATION_NOTES[0])
        self.assertIn("It works everywhere", s.NOTIFICATION_NOTES[1])
        self.assertIn("      The bot can also control the server.", lines)
        self.assertNotIn("recommended", " ".join(s.NOTIFICATION_LABELS), "the summary shows the plain name")


class LowSpaceAnswer(unittest.TestCase):
    def tearDown(self):
        answers.reset()

    def test_the_prepared_answer_replaces_the_question(self):
        answers.install(answers.Store({"accept_low_space": "yes"}))
        self.assertEqual(answers.lookup("accept_low_space"), "yes")

    def test_only_yes_is_accepted(self):
        self.assertIsNone(answers.validate_value("accept_low_space", "yes"))
        self.assertIsNotNone(answers.validate_value("accept_low_space", "no"))


if __name__ == "__main__":
    unittest.main()
