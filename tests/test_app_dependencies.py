"""Cross-project ordering and fail-closed dependency tests."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_dependencies import plan_start
from app_manifest import ManifestError


def record(slug, deps=(), state="deployed"):
    return {"entry": {"slug": slug, "deployment": state},
            "manifest": {"dependencies": list(deps)}}


class TestAppDependencies(unittest.TestCase):
    def test_stable_order_preserves_unrelated_selection(self):
        records = [record("web", ["db"]), record("db"), record("worker")]
        report = plan_start(records, ["web", "worker", "db"])
        self.assertTrue(report["ready"])
        self.assertEqual(report["order"], ["worker", "db", "web"])
        self.assertFalse(report["execution_enabled"])

    def test_external_dependency_requires_verified_running(self):
        records = [record("web", ["db"]), record("db")]
        self.assertFalse(plan_start(records, ["web"])["ready"])
        self.assertTrue(plan_start(records, ["web"],
                                   is_running=lambda _: True)["ready"])
        self.assertFalse(plan_start(records, ["web"],
                                    is_running=lambda _: None)["ready"])

    def test_running_core_dependency_is_accepted(self):
        core = {"entry": {"slug": "pihole", "always": True},
                "manifest": {}}
        report = plan_start([record("web", ["pihole"]), core], ["web"],
                            is_running=lambda slug: slug == "pihole")
        self.assertTrue(report["ready"])
        self.assertEqual(report["order"], ["web"])

    def test_missing_or_saved_dependency_blocks_start(self):
        self.assertFalse(plan_start([record("web", ["missing"])],
                                    ["web"])["ready"])
        self.assertFalse(plan_start([record("web", ["db"]),
                                     record("db", state="saved")],
                                    ["web"], is_running=lambda _: True)["ready"])

    def test_cycles_are_refused(self):
        with self.assertRaises(ManifestError):
            plan_start([record("a", ["b"]), record("b", ["a"])],
                       ["a", "b"])

    def test_docker_internal_dependencies_are_not_reimplemented(self):
        report = plan_start([record("web")], ["web"])
        self.assertEqual(report["intra_project_dependencies"], "docker-compose")


if __name__ == "__main__":
    unittest.main()
