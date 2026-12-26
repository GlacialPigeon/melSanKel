"""Batch checks preserve selection order and reject conflicts before mutations."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_batch import check_batch, check_batch_infrastructure
from app_registry import register


class TestBatchPreflight(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "_lab").mkdir()
        self.stages = []

    def add(self, slug):
        manifest = {"schema_version": 1,
                    "app": {"name": slug, "slug": slug},
                    "source": {"type": "compose", "file": "compose.yaml"},
                    "web": {"enabled": False}}
        register(self.root, manifest, "example.org",
                 core=[] if not self.stages else None)
        stage = self.root / ("stage-" + slug)
        stage.mkdir()
        (stage / "manifest.json").write_text(json.dumps(manifest))
        (stage / "compose.yaml").write_text("services:\n  app:\n    image: busybox:latest\n")
        (stage / "dependencies.json").write_text("{}")
        (stage / "README.txt").write_text("Prepared stage")
        self.stages.append(stage)

    def test_selection_order(self):
        self.add("first")
        self.add("second")
        def ready(stage):
            return {"ready": True, "slug": stage.name.removeprefix("stage-"),
                    "ports": {"ports": [], "available_now": True}}
        result = check_batch(self.root, self.stages[::-1], check=ready)
        self.assertTrue(result["ready"])
        self.assertEqual(result["order"], ["second", "first"])
        self.assertFalse(result["execution_enabled"])
        self.assertEqual(result["execution_mode"], "sequential")
        self.assertEqual(result["rollback_scope"], "failed-app-only")
        self.assertTrue(result["successful_apps_remain_deployed"])
        self.assertFalse((self.root / "first").exists())

    def test_incomplete_stage_blocks_before_compose_checks(self):
        self.add("first")
        (self.stages[0] / "dependencies.json").unlink()
        calls = []
        with self.assertRaises(Exception):
            check_batch(self.root, self.stages, check=lambda _: calls.append(True))
        self.assertEqual(calls, [])

    def test_failed_individual_preflight_reports_blocker(self):
        self.add("first")
        self.add("second")
        def check(stage):
            slug = stage.name.removeprefix("stage-")
            return {"ready": slug == "first", "slug": slug,
                    "reason": "missing dependency" if slug == "second" else "ok",
                    "ports": {"ports": [], "available_now": True}}
        result = check_batch(self.root, self.stages, check=check)
        self.assertFalse(result["ready"])
        self.assertEqual(result["blockers"],
                         [{"slug": "second", "reason": "missing dependency"}])
        self.assertFalse(result["execution_enabled"])

    def test_failed_preflight_with_malformed_inventory_is_blocked(self):
        self.add("first")
        result = check_batch(self.root, self.stages,
                             check=lambda _: {"ready": False,
                                              "slug": "first",
                                              "reason": "Docker unavailable",
                                              "ports": ["unreadable"]})
        self.assertFalse(result["ready"])
        self.assertEqual(result["blockers"][0]["reason"], "Docker unavailable")
        self.assertFalse(result["execution_enabled"])

    def test_missing_port_inventory_blocks_batch(self):
        self.add("first")
        result = check_batch(self.root, self.stages,
                             check=lambda _: {"ready": True, "slug": "first"})
        self.assertFalse(result["ready"])
        self.assertEqual(result["blockers"][0]["slug"], "first")
        self.assertFalse(result["execution_enabled"])

    def test_manifest_mutation_mid_preflight_blocks_batch(self):
        self.add("first")
        def changed(stage):
            manifest_path = stage / "manifest.json"
            modified = json.loads(manifest_path.read_text())
            modified["app"]["name"] = "Changed"
            manifest_path.write_text(json.dumps(modified))
            return {"ready": True, "slug": "first",
                    "ports": {"ports": [], "available_now": True}}
        with self.assertRaises(Exception):
            check_batch(self.root, self.stages, check=changed)
        self.assertFalse((self.root / "first").exists())

    def test_env_change_mid_batch_preflight_blocks_everything(self):
        self.add("first")
        (self.stages[0] / ".env").write_text("KEY=old")
        def changed(stage):
            (stage / ".env").write_text("KEY=new")
            return {"ready": True, "slug": "first",
                    "ports": {"ports": [], "available_now": True}}
        with self.assertRaises(Exception):
            check_batch(self.root, self.stages, check=changed)
        self.assertFalse((self.root / "first").exists())

    def test_new_env_during_batch_preflight_is_rejected(self):
        self.add("first")
        def changed(stage):
            (stage / ".env").write_text("KEY=new")
            return {"ready": True, "slug": "first",
                    "ports": {"ports": [], "available_now": True}}
        with self.assertRaises(Exception):
            check_batch(self.root, self.stages, check=changed)
        self.assertFalse((self.root / "first").exists())

    def test_user_override_modified_during_batch_preflight_is_rejected(self):
        self.add("first")
        path = self.stages[0] / "compose.override.yaml"
        path.write_text("services:\n  app:\n    image: busybox:1\n")
        def changed(stage):
            path.write_text("services:\n  app:\n    image: busybox:2\n")
            return {"ready": True, "slug": "first",
                    "ports": {"ports": [], "available_now": True}}
        with self.assertRaises(Exception):
            check_batch(self.root, self.stages, check=changed)
        self.assertFalse((self.root / "first").exists())

    def test_new_user_override_during_batch_preflight_is_rejected(self):
        self.add("first")
        def changed(stage):
            (stage / "compose.restore.yaml").write_text(
                "services:\n  app:\n    image: busybox:2\n")
            return {"ready": True, "slug": "first",
                    "ports": {"ports": [], "available_now": True}}
        with self.assertRaises(Exception):
            check_batch(self.root, self.stages, check=changed)
        self.assertFalse((self.root / "first").exists())

    def test_integration_preflight_blocks_whole_batch_without_probes(self):
        self.add("first")
        self.add("second")
        def ready(stage):
            return {"ready": True, "slug": stage.name.removeprefix("stage-"),
                    "ports": {"ports": [], "available_now": True}}
        result = check_batch_infrastructure(self.root, self.stages, check=ready)
        self.assertFalse(result["ready"])
        self.assertFalse(result["execution_enabled"])
        self.assertEqual(set(result["integration_checks"]), {"first", "second"})
        self.assertTrue(any(item["slug"] == "first" for item in result["blockers"]))
        self.assertFalse((self.root / "first").exists())

    def test_conflicting_batch_ports_block_all(self):
        self.add("first")
        self.add("second")
        def ready(stage):
            return {"ready": True, "slug": stage.name.removeprefix("stage-"),
                    "ports": {"ports": [{"host": "0.0.0.0", "port": 8080,
                                          "protocol": "tcp"}], "available_now": True}}
        report = check_batch(self.root, self.stages, check=ready)
        self.assertFalse(report["ready"])
        self.assertEqual(report["batch_port_conflicts"][0]["second_app"], "second")
        self.assertFalse((self.root / "first").exists())
        self.assertFalse((self.root / "second").exists())


if __name__ == "__main__":
    unittest.main()
