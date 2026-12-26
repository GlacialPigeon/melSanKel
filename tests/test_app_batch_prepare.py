"""Sequential filesystem-only batch preparation tests."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_batch_prepare import prepare_batch
from app_registry import register, set_deployment


class TestBatchPrepare(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.stages = []
        for slug in ("first", "second", "third"):
            manifest = {"schema_version": 1,
                        "app": {"name": slug, "slug": slug},
                        "source": {"type": "compose", "file": "compose.yaml"},
                        "web": {"enabled": False}}
            register(self.root, manifest, "example.org",
                     core=[] if not self.stages else None)
            folder = self.root / ("stage-" + slug)
            folder.mkdir()
            (folder / "manifest.json").write_text(json.dumps(manifest))
            (folder / "compose.yaml").write_text(
                "services:\n  app:\n    image: busybox:latest\n")
            (folder / "dependencies.json").write_text("{}")
            (folder / "README.txt").write_text("Prepared only")
            self.stages.append(folder)

    @staticmethod
    def check(stage):
        return {"ready": True, "slug": stage.name.removeprefix("stage-"),
                "ports": {"available_now": True, "ports": []}}

    def test_early_stage_mutation_during_later_preflight_blocks_everything(self):
        from app_manifest import ManifestError
        def check(stage):
            if stage.name == "stage-third":
                (self.stages[0] / "compose.yaml").write_text("services: {}")
            return self.check(stage)
        with self.assertRaises(ManifestError):
            prepare_batch(self.root, self.stages, check=check)
        for slug in ("first", "second", "third"):
            self.assertFalse((self.root / slug).exists())

    def test_preflight_failure_creates_nothing(self):
        result = prepare_batch(
            self.root, self.stages,
            check=lambda stage: {**self.check(stage),
                                 "ready": stage.name != "stage-second"})
        self.assertEqual(result["status"], "blocked")
        self.assertFalse((self.root / "first").exists())
        self.assertFalse((self.root / "second").exists())

    def test_failure_stops_remaining_and_keeps_first(self):
        calls = []
        def prepare(stage, root, *, check):
            slug = stage.name.removeprefix("stage-")
            calls.append(slug)
            if slug == "second":
                raise RuntimeError("simulation")
            set_deployment(root, slug, "prepared")
            from app_transaction import begin, mark, finish, STEPS
            begin(root, slug)
            mark(root, slug, "project", "running")
            mark(root, slug, "project", "done")
            for step in STEPS[1:]:
                mark(root, slug, step, "skipped")
            finish(root, slug)
            return {"state": "prepared"}
        result = prepare_batch(self.root, self.stages, check=self.check,
                               prepare=prepare)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["prepared"], ["first"])
        self.assertEqual(result["failed"], "second")
        self.assertEqual(result["remaining"], ["third"])
        self.assertEqual(result["rollback"], "not-confirmed")
        self.assertEqual(calls, ["first", "second"])

    def test_failed_app_does_not_demote_previous_preparations(self):
        from app_registry import read_user_apps
        import app_install

        actual = app_install.prepare_registered
        def fail_second(stage, stacks, *, check):
            if stage.name == "stage-second":
                raise OSError("simulated staging failure")
            return actual(stage, stacks, check=check)
        result = prepare_batch(self.root, self.stages,
                               check=self.check, prepare=fail_second)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["prepared"], ["first"])
        self.assertEqual(result["failed"], "second")
        self.assertEqual(result["remaining"], ["third"])
        states = {item["entry"]["slug"]: item["entry"]["deployment"]
                  for item in read_user_apps(self.root)}
        self.assertEqual(states, {"first": "prepared",
                                  "second": "saved", "third": "saved"})
        self.assertTrue((self.root / "first" / "compose.yaml").is_file())
        self.assertFalse((self.root / "third").exists())

    def test_corrupt_journal_never_hides_batch_failure(self):
        def prepare(stage, stacks, *, check):
            if stage.name == "stage-first":
                path = stacks / "_lab" / "app-transactions" / "first.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{invalid")
                raise OSError("preparation failed")
        result = prepare_batch(self.root, self.stages,
                               check=self.check, prepare=prepare)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["failed"], "first")
        self.assertEqual(result["transaction"], "not-found")
        self.assertEqual(result["rollback"], "not-confirmed")

    def test_early_user_override_mutation_during_later_preflight_blocks_batch(self):
        from app_manifest import ManifestError
        override = self.stages[0] / "compose.override.yml"
        override.write_text("services:\n  app:\n    image: busybox:1\n")
        def check(stage):
            if stage.name == "stage-third":
                override.write_text("services:\n  app:\n    image: busybox:2\n")
            return self.check(stage)
        with self.assertRaises(ManifestError):
            prepare_batch(self.root, self.stages, check=check)
        for slug in ("first", "second", "third"):
            self.assertFalse((self.root / slug).exists())

    def test_real_preparation_preserves_source_override_layers(self):
        for stage in self.stages:
            (stage / "compose.override.yaml").write_text(
                "services:\n  app:\n    environment:\n      FLAG: present\n")
            (stage / "compose.restore.yaml").write_text(
                "services:\n  app:\n    image: busybox:1\n")
        result = prepare_batch(self.root, self.stages, check=self.check)
        self.assertEqual(result["status"], "completed")
        for slug, stage in zip(("first", "second", "third"), self.stages):
            for name in ("compose.override.yaml", "compose.restore.yaml"):
                self.assertEqual((self.root / slug / name).read_bytes(),
                                 (stage / name).read_bytes())

    def test_real_filesystem_preparation_all_apps(self):
        result = prepare_batch(self.root, self.stages, check=self.check)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["prepared"], ["first", "second", "third"])
        for slug in result["prepared"]:
            self.assertTrue((self.root / slug / "compose.yaml").is_file())


if __name__ == "__main__":
    unittest.main()
