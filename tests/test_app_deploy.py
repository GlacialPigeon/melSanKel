"""Deployment readiness gate tests: no real Docker calls."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_deploy import check_staged
from app_manifest import ManifestError


def manifest():
    return {
        "schema_version": 1,
        "app": {"name": "Example", "slug": "example"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": False},
    }


class TestDeploymentGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "manifest.json").write_text(json.dumps(manifest()))
        (self.folder / "compose.yaml").write_text(
            "services:\n  app:\n    image: nginx:alpine\n")

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_ready_only_after_compose_validation(self, run, inventory):
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {"services": {"app": {"image": "nginx:alpine"}}}), stderr="")
        result = check_staged(self.folder)
        self.assertTrue(result["ready"])
        self.assertEqual(result["compose"], "PASS")
        args = run.call_args.args[0]
        self.assertEqual(args[-4:], ["config", "--format", "json", "--no-env-resolution"])
        self.assertNotIn("up", args)
        self.assertNotIn("pull", args)

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_compose_failure_hides_secrets(self, run, inventory):
        run.return_value = SimpleNamespace(
            returncode=1, stdout="", stderr="SECRET_PASSWORD=private-value")
        result = check_staged(self.folder)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "FAIL")
        self.assertNotIn("private-value", str(result))

    @patch("app_deploy.docker_bindings", side_effect=RuntimeError("offline"))
    @patch("app_deploy.subprocess.run")
    def test_missing_docker_inventory_returns_blocked_not_exception(self, run, inventory):
        result = check_staged(self.folder)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "NOT_RUN")
        self.assertIn("Docker", result["reason"])
        run.assert_not_called()

    @patch("app_deploy.subprocess.run")
    def test_missing_env_blocks_docker_call(self, run):
        (self.folder / "compose.yaml").write_text(
            "services:\n  app:\n    image: nginx:alpine\n    env_file: missing.env\n")
        result = check_staged(self.folder)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "NOT_RUN")
        run.assert_not_called()

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_manifest_web_service_must_exist(self, run, inventory):
        document = manifest()
        document["web"] = {"enabled": True, "service": "missing", "port": 8080,
                           "subdomain": "example"}
        (self.folder / "manifest.json").write_text(json.dumps(document))
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {"services": {"app": {"image": "nginx:alpine"}}}), stderr="")
        with self.assertRaises(ManifestError):
            check_staged(self.folder)
        run.assert_called_once()

    @patch("app_deploy.subprocess.run")
    def test_manifest_compose_filename_must_match(self, run):
        document = manifest()
        document["source"]["file"] = "different.yaml"
        (self.folder / "manifest.json").write_text(json.dumps(document))
        with self.assertRaises(ManifestError):
            check_staged(self.folder)
        run.assert_not_called()

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_all_source_layers_are_passed_to_compose_in_order(self, run, inventory):
        for filename in ("compose.override.yaml", "compose.override.yml",
                         "compose.restore.yaml", "compose.melsankel.yaml"):
            (self.folder / filename).write_text(
                "services:\n  app:\n    image: nginx:stable\n")
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {"services": {"app": {"image": "nginx:stable"}}}), stderr="")
        result = check_staged(self.folder)
        self.assertTrue(result["ready"])
        args = run.call_args.args[0]
        paths = [args[index + 1] for index, item in enumerate(args[:-1]) if item == "-f"]
        self.assertEqual([Path(item).name for item in paths],
                         ["compose.yaml", "compose.override.yaml",
                          "compose.override.yml", "compose.restore.yaml"])
        self.assertFalse(any("compose.melsankel.yaml" in item for item in args))

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.check_ports")
    @patch("app_deploy.subprocess.run")
    def test_effective_override_image_and_ports_drive_preflight(self, run, ports, inventory):
        (self.folder / "compose.override.yaml").write_text(
            "services:\n  app:\n    image: nginx:stable\n"
            "    ports:\n      - '127.0.0.1:18080:80'\n")
        model = {"services": {"app": {"image": "nginx:stable", "ports": [{
            "mode": "ingress", "target": 80, "published": "18080",
            "host_ip": "127.0.0.1", "protocol": "tcp"}]}}}
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(model), stderr="")
        ports.return_value = {"available_now": False, "ports": [],
                              "conflicts": [{"kind": "docker"}], "warnings": []}
        result = check_staged(self.folder)
        self.assertFalse(result["ready"])
        self.assertEqual(result["reason"],
                         "Requested host ports conflict with Docker or host bindings")
        self.assertEqual(ports.call_args.args[0], model)

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_malformed_compose_json_is_rejected_without_leaking_secrets(self, run, inventory):
        run.return_value = SimpleNamespace(returncode=0,
                                           stdout="SECRET_PASSWORD=private-value",
                                           stderr="private-value")
        result = check_staged(self.folder)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "FAIL")
        self.assertNotIn("private-value", str(result))

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_effective_compose_service_without_image_is_rejected(self, run, inventory):
        run.return_value = SimpleNamespace(returncode=0,
                                           stdout=json.dumps({"services": {
                                               "app": {"ports": []}}}), stderr="")
        result = check_staged(self.folder)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "FAIL")

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_optional_web_service_can_be_in_source_override(self, run, inventory):
        manifest_doc = manifest()
        manifest_doc["web"] = {"enabled": True, "service": "proxy",
                                "port": 8080, "subdomain": "example"}
        (self.folder / "manifest.json").write_text(json.dumps(manifest_doc))
        (self.folder / "compose.override.yaml").write_text(
            "services:\n  proxy:\n    image: nginx:alpine\n")
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {"services": {"app": {"image": "nginx:alpine"},
                          "proxy": {"image": "nginx:alpine"}}}), stderr="")
        self.assertTrue(check_staged(self.folder)["ready"])

    @patch("app_deploy.subprocess.run")
    def test_symlinked_source_override_is_rejected_before_docker(self, run):
        (self.folder / "compose.override.yml").symlink_to(self.folder / "compose.yaml")
        with self.assertRaises(ManifestError):
            check_staged(self.folder)
        run.assert_not_called()

    @patch("app_deploy.subprocess.run")
    def test_override_dependency_blocks_docker_validation(self, run):
        (self.folder / "compose.override.yaml").write_text(
            "services:\n  app:\n    env_file: missing.env\n")
        result = check_staged(self.folder)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "NOT_RUN")
        run.assert_not_called()

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_wud_preview_validates_in_memory_managed_compose(self, run, inventory):
        (self.folder / "compose.override.yaml").write_text(
            "services:\n  app:\n    image: nginx:stable\n")
        original = (self.folder / "compose.override.yaml").read_bytes()
        source_model = {"services": {"app": {
            "image": "nginx:stable", "labels": {"existing": "preserved"}}}}
        managed_model = {"services": {"app": {
            "image": "nginx:stable", "labels": {
                "existing": "preserved", "wud.watch": "true",
                "wud.watch.digest": "true"}}}}
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout=json.dumps(source_model), stderr=""),
            SimpleNamespace(returncode=0, stdout=json.dumps(managed_model), stderr=""),
        ]
        result = check_staged(self.folder, verify_wud=True)
        self.assertTrue(result["ready"])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args.args[0][-6:],
                         ["-f", "-", "config", "--format", "json", "--no-env-resolution"])
        generated = run.call_args.kwargs["input"]
        self.assertIn("wud.watch:", generated)
        self.assertIn("wud.watch.digest:", generated)
        self.assertNotIn("up", run.call_args.args[0])
        self.assertFalse((self.folder / "compose.melsankel.yaml").exists())
        self.assertEqual((self.folder / "compose.override.yaml").read_bytes(), original)

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_wud_preview_rejects_false_in_source_override(self, run, inventory):
        (self.folder / "compose.restore.yaml").write_text(
            "services:\n  app:\n    labels:\n      wud.watch: 'false'\n")
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {"services": {"app": {"image": "nginx:alpine"}}}), stderr="")
        result = check_staged(self.folder, verify_wud=True)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "FAIL")
        self.assertEqual(run.call_count, 1)

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_wud_preview_rejects_nonlabel_mutation(self, run, inventory):
        source_model = {"services": {"app": {"image": "nginx:alpine"}}}
        changed = {"services": {"app": {
            "image": "nginx:wrong", "labels": {
                "wud.watch": "true", "wud.watch.digest": "true"}}}}
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout=json.dumps(source_model), stderr=""),
            SimpleNamespace(returncode=0, stdout=json.dumps(changed), stderr=""),
        ]
        result = check_staged(self.folder, verify_wud=True)
        self.assertFalse(result["ready"])
        self.assertEqual(result["compose"], "FAIL")

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_wud_preview_rejects_invalid_merged_json_without_leak(self, run, inventory):
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout=json.dumps(
                {"services": {"app": {"image": "nginx:alpine"}}}), stderr=""),
            SimpleNamespace(returncode=0, stdout="SECRET_PASSWORD=private-value",
                            stderr="private-value"),
        ]
        result = check_staged(self.folder, verify_wud=True)
        self.assertFalse(result["ready"])
        self.assertNotIn("private-value", str(result))

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_wud_disabled_never_generates_managed_config(self, run, inventory):
        doc = manifest()
        doc["integrations"] = {"wud": False}
        (self.folder / "manifest.json").write_text(json.dumps(doc))
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {"services": {"app": {"image": "nginx:alpine"}}}), stderr="")
        self.assertTrue(check_staged(self.folder, verify_wud=True)["ready"])
        self.assertEqual(run.call_count, 1)

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_wud_preview_does_not_take_over_existing_managed_file(self, run, inventory):
        managed = self.folder / "compose.melsankel.yaml"
        managed.write_text("unrelated user data")
        run.return_value = SimpleNamespace(returncode=0, stdout=json.dumps(
            {"services": {"app": {"image": "nginx:alpine"}}}), stderr="")
        with self.assertRaises(ManifestError):
            check_staged(self.folder, verify_wud=True)
        self.assertEqual(managed.read_text(), "unrelated user data")
        self.assertEqual(run.call_count, 1)

    @patch("app_deploy.docker_bindings", return_value=[])
    @patch("app_deploy.subprocess.run")
    def test_wud_preview_labels_services_added_by_source_overrides(self, run, inventory):
        (self.folder / "compose.override.yaml").write_text(
            "services:\n  worker:\n    image: busybox:1.37\n")
        source_model = {"services": {
            "app": {"image": "nginx:alpine"},
            "worker": {"image": "busybox:1.37"}}}
        final_model = {"services": {
            "app": {"image": "nginx:alpine",
                    "labels": {"wud.watch": "true", "wud.watch.digest": "true"}},
            "worker": {"image": "busybox:1.37",
                       "labels": {"wud.watch": "true", "wud.watch.digest": "true"}}}}
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout=json.dumps(source_model), stderr=""),
            SimpleNamespace(returncode=0, stdout=json.dumps(final_model), stderr=""),
        ]
        self.assertTrue(check_staged(self.folder, verify_wud=True)["ready"])
        self.assertIn("worker:", run.call_args.kwargs["input"])

    @patch("app_deploy.subprocess.run")
    def test_symlink_manifest_rejected(self, run):
        original = self.folder / "manifest.json"
        target = self.folder / "original.json"
        original.rename(target)
        original.symlink_to(target)
        with self.assertRaises(ManifestError):
            check_staged(self.folder)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
