"""Durable transaction journal tests, without Docker or network calls."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_manifest import ManifestError
from app_transaction import STEPS, begin, finish, incomplete, mark, read, journal_path, require_recovery, mark_rolled_back


class TestAppTransaction(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_begin_and_reopen(self):
        self.assertEqual(begin(self.root, "demo")["status"], "open")
        archived = list(journal_path(self.root, "demo").parent.glob("demo.previous-*.json"))
        self.assertEqual(archived, [])
        self.assertTrue(incomplete(self.root, "demo"))
        with self.assertRaises(FileExistsError):
            begin(self.root, "demo")
        self.assertEqual(read(self.root, "demo")["steps"]["project"], "pending")

    def test_valid_transitions(self):
        begin(self.root, "demo")
        mark(self.root, "demo", "project", "running")
        mark(self.root, "demo", "project", "done")
        mark(self.root, "demo", "docker", "running")
        mark(self.root, "demo", "docker", "failed")
        mark(self.root, "demo", "docker", "running")
        mark(self.root, "demo", "docker", "done")
        for step in STEPS:
            if step not in ("project", "docker"):
                mark(self.root, "demo", step, "skipped")
        self.assertEqual(finish(self.root, "demo")["status"], "completed")
        self.assertFalse(incomplete(self.root, "demo"))

    def test_no_finish_without_docker(self):
        begin(self.root, "demo")
        mark(self.root, "demo", "project", "running")
        mark(self.root, "demo", "project", "done")
        with self.assertRaises(ManifestError):
            finish(self.root, "demo")

    def test_deploy_without_start_marks_docker_skipped(self):
        begin(self.root, "demo")
        mark(self.root, "demo", "project", "running")
        mark(self.root, "demo", "project", "done")
        mark(self.root, "demo", "docker", "skipped")
        for step in STEPS:
            if step not in ("project", "docker"):
                mark(self.root, "demo", step, "skipped")
        self.assertEqual(finish(self.root, "demo")["status"], "completed")

    def test_pending_integrations_block_completion(self):
        begin(self.root, "demo")
        mark(self.root, "demo", "project", "running")
        mark(self.root, "demo", "project", "done")
        mark(self.root, "demo", "docker", "skipped")
        with self.assertRaises(ManifestError):
            finish(self.root, "demo")

    def test_no_skip_running_state(self):
        begin(self.root, "demo")
        with self.assertRaises(ManifestError):
            mark(self.root, "demo", "project", "done")

    def test_interrupted_operation_requires_recovery(self):
        begin(self.root, "demo")
        mark(self.root, "demo", "project", "running")
        result = require_recovery(self.root, "demo")
        self.assertEqual(result["status"], "needs-recovery")
        self.assertTrue(incomplete(self.root, "demo"))
        with self.assertRaises(ManifestError):
            mark(self.root, "demo", "project", "done")

    def test_closed_rollback_can_be_retried(self):
        begin(self.root, "demo")
        mark_rolled_back(self.root, "demo")
        self.assertFalse(incomplete(self.root, "demo"))
        self.assertEqual(begin(self.root, "demo")["status"], "open")
        archive = list(journal_path(self.root, "demo").parent.glob("demo.previous-*.json"))
        self.assertEqual(len(archive), 1)
        self.assertEqual(json.loads(archive[0].read_text())["status"], "rolled-back")

    def test_unfinished_transaction_blocks_retry(self):
        begin(self.root, "demo")
        with self.assertRaises(FileExistsError):
            begin(self.root, "demo")

    def test_corrupt_journal_refused(self):
        begin(self.root, "demo")
        path = journal_path(self.root, "demo")
        path.write_text('{"invalid":true}')
        with self.assertRaises(ManifestError):
            read(self.root, "demo")

    def test_symlink_refused(self):
        location = journal_path(self.root, "demo")
        location.parent.mkdir(parents=True)
        other = self.root / "other.json"
        other.write_text("private")
        location.symlink_to(other)
        with self.assertRaises(ManifestError):
            begin(self.root, "demo")
        self.assertEqual(other.read_text(), "private")

    def test_does_not_store_app_payload_or_secrets(self):
        begin(self.root, "demo")
        text = journal_path(self.root, "demo").read_text()
        self.assertNotIn("password", text.lower())
        self.assertEqual(json.loads(text)["slug"], "demo")


class CreatedRecordTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_records_survive_and_close_with_the_journal(self):
        import app_transaction as t
        t.begin(self.root, "demo")
        t.record(self.root, "demo", "started")
        t.record(self.root, "demo", "npm", "demo.example.org")
        self.assertEqual(t.read(self.root, "demo")["created"], {"started": True, "npm": "demo.example.org"})
        t.require_recovery(self.root, "demo")
        t.record(self.root, "demo", "monitor")  # recovery may still add what it finds
        t.mark_rolled_back(self.root, "demo")
        self.assertEqual(t.read(self.root, "demo")["status"], "rolled-back")

    def test_unknown_keys_and_closed_journals_are_refused(self):
        import app_transaction as t
        from app_manifest import ManifestError
        t.begin(self.root, "demo")
        with self.assertRaises(ManifestError):
            t.record(self.root, "demo", "secrets", True)
        t.mark_rolled_back(self.root, "demo")
        with self.assertRaises(ManifestError):
            t.record(self.root, "demo", "started")


if __name__ == "__main__":
    unittest.main()
