"""The full managed layer: image, labels and the lab network, never the user's Compose file."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import yaml
import app_deploy
from app_generate_wud import (LAB_NETWORK, OVERRIDE_FILENAME, render_wud_override)
from app_manifest import ManifestError

PROJECT = "/opt/stacks/demo"


def manifest(web=True, npm=True):
    npm = npm and web
    return {"schema_version": 1, "app": {"name": "Demo", "slug": "demo"},
            "source": {"type": "compose", "file": "compose.yaml"},
            "web": {"enabled": web, "service": "app", "port": 80, "subdomain": "demo"} if web else {"enabled": False},
            "integrations": {"wud": True} if npm else
            {"wud": True, "npm": False, "dns": False, "https": False, "homepage": False}}


def effective(**app):
    service = {"image": "nginx:1.28", "networks": {"default": None}}
    service.update(app)
    return {"services": {"app": service, "db": {"image": "postgres:16"}},
            "networks": {"default": {"name": "demo_default"}}}


def layer(doc=None, m=None, **kw):
    return yaml.safe_load(render_wud_override(m or manifest(), doc or effective(), project_dir=PROJECT, **kw))


class GeneratorTests(unittest.TestCase):
    def test_every_service_gets_image_and_labels(self):
        result = layer()
        for name, image in (("app", "nginx:1.28"), ("db", "postgres:16")):
            service = result["services"][name]
            self.assertEqual(service["image"], image)
            self.assertEqual(service["labels"]["wud.watch"], "true")
            self.assertEqual(service["labels"]["wud.watch.digest"], "true")
            self.assertEqual(service["labels"]["io.melsankel.managed"], "true")
            self.assertEqual(service["labels"]["io.melsankel.app"], "demo")
            self.assertEqual(service["labels"]["wud.compose.file"], PROJECT + "/" + OVERRIDE_FILENAME)
        self.assertEqual(result["services"]["app"]["labels"]["wud.display.name"], "Demo")
        self.assertEqual(result["services"]["db"]["labels"]["wud.display.name"], "Demo / db")

    def test_only_the_web_service_joins_the_lab_network_and_keeps_its_own(self):
        result = layer()
        self.assertEqual(result["services"]["app"]["networks"],
                         {"default": {}, LAB_NETWORK: {"aliases": ["demo"]}})
        self.assertNotIn("networks", result["services"]["db"])
        self.assertEqual(result["networks"], {LAB_NETWORK: {"external": True, "name": LAB_NETWORK}})

    def test_headless_or_proxyless_application_never_joins_the_lab_network(self):
        for m in (manifest(web=False), manifest(npm=False)):
            result = layer(m=m)
            self.assertNotIn("networks", result)
            self.assertNotIn("networks", result["services"]["app"])

    def test_host_network_and_clashing_network_need_review(self):
        for doc in (effective(network_mode="host"),
                    dict(effective(), networks={LAB_NETWORK: {}}),
                    effective(networks={LAB_NETWORK: {}})):
            with self.assertRaises(ManifestError):
                layer(doc=doc)

    def test_a_compose_that_already_joined_the_external_lab_network_is_accepted_as_it_is(self):
        doc = dict(effective(networks={"default": None, LAB_NETWORK: None}),
                   networks={"default": {"name": "demo_default"}, LAB_NETWORK: {"name": LAB_NETWORK, "external": True}})
        result = layer(doc=doc)
        self.assertNotIn("networks", result)
        self.assertNotIn("networks", result["services"]["app"])
        internal = dict(doc, networks={LAB_NETWORK: {"name": "other"}})
        with self.assertRaises(ManifestError):
            layer(doc=internal)

    def test_existing_melsankel_labels_need_review(self):
        for key in ("io.melsankel.managed", "io.melsankel.app", "wud.compose.file"):
            with self.assertRaises(ManifestError):
                layer(doc=effective(labels={key: "x"}))

    def test_user_display_name_is_kept(self):
        result = layer(doc=effective(labels={"wud.display.name": "Mine"}))
        self.assertNotIn("wud.display.name", result["services"]["app"]["labels"])

    def test_without_project_dir_the_old_layer_is_unchanged(self):
        old = yaml.safe_load(render_wud_override(manifest(), effective()))
        self.assertEqual(old, {"services": {n: {"labels": {"wud.watch": "true", "wud.watch.digest": "true"}}
                                            for n in ("app", "db")}})


class ValidatorTests(unittest.TestCase):
    def test_tampered_layer_is_refused(self):
        good = layer()
        applied = json.loads(json.dumps(effective()))
        self.assertFalse(app_deploy._managed_layer_applied(effective(), applied, good))  # nothing applied
        bad = json.loads(json.dumps(good))
        bad["services"]["app"]["image"] = "evil:1"
        self.assertFalse(app_deploy._managed_layer_applied(effective(), applied, bad))


@unittest.skipUnless(shutil.which("docker") and subprocess.run(
    ["docker", "compose", "version"], capture_output=True).returncode == 0, "docker compose is not installed")
class RealComposeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = ("services:\n  app:\n    image: nginx:1.28\n    ports: ['18080:80']\n"
                       "  db:\n    image: postgres:16\n    environment: {POSTGRES_PASSWORD: x}\n")
        (self.folder / "compose.yaml").write_text(self.source)
        (self.folder / ".env").write_text("")
        (self.folder / "manifest.json").write_text(json.dumps(manifest()))

    def check(self):
        with patch.object(app_deploy, "docker_bindings", return_value=[]):
            return app_deploy.check_staged(self.folder, verify_wud=True, _capture_wud=True,
                                           project_dir=PROJECT)

    def test_layer_validates_and_merges_with_the_user_file_untouched(self):
        result = self.check()
        self.assertTrue(result["ready"], result)
        (self.folder / OVERRIDE_FILENAME).write_text(result["_managed_wud_yaml"])
        out = subprocess.run(
            ["docker", "compose", "--project-directory", str(self.folder), "-f", "compose.yaml",
             "-f", OVERRIDE_FILENAME, "config", "--format", "json"], cwd=self.folder,
            capture_output=True, text=True, check=True).stdout
        merged = json.loads(out)["services"]
        self.assertIn(LAB_NETWORK, merged["app"]["networks"])
        self.assertIn("default", merged["app"]["networks"])
        self.assertNotIn(LAB_NETWORK, merged["db"].get("networks", {}))
        self.assertEqual(merged["app"]["labels"]["io.melsankel.app"], "demo")
        self.assertEqual((self.folder / "compose.yaml").read_text(), self.source)

    def test_host_network_is_not_ready(self):
        (self.folder / "compose.yaml").write_text(
            "services:\n  app:\n    image: nginx:1.28\n    network_mode: host\n")
        result = self.check()
        self.assertFalse(result["ready"])


if __name__ == "__main__":
    unittest.main()
