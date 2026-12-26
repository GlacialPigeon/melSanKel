"""Offline, side-effect-free WUD Compose generator regression tests."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import yaml
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_generate_wud import OVERRIDE_FILENAME, OPT_IN_LABELS, build_wud_override, render_wud_override
from app_manifest import ManifestError


def manifest(enabled=True, web=True):
    return {
        "schema_version": 1,
        "app": {"name": "Example", "slug": "example"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": ({"enabled": True, "service": "web", "port": 8080,
                 "subdomain": "example"} if web else {"enabled": False}),
        "integrations": {"wud": enabled},
    }


def source():
    return {"services": {
        "web": {"image": "nginx:1.28", "labels": {"third.party": "user"}},
        "db": {"image": "mariadb:11.4", "volumes": ["data:/var/lib/mysql"]},
    }, "volumes": {"data": {}}}


class WudGeneratorTests(unittest.TestCase):
    def test_managed_filename(self):
        self.assertEqual(OVERRIDE_FILENAME, "compose.melsankel.yaml")

    def test_every_service_gets_both_labels(self):
        self.assertEqual(build_wud_override(manifest(), source()), {
            "services": {"web": {"labels": OPT_IN_LABELS},
                         "db": {"labels": OPT_IN_LABELS}}})

    def test_generated_yaml_is_valid(self):
        rendered = render_wud_override(manifest(), source())
        self.assertEqual(yaml.safe_load(rendered),
                         build_wud_override(manifest(), source()))
        self.assertTrue(rendered.endswith("\n"))

    def test_output_is_deterministic(self):
        self.assertEqual(render_wud_override(manifest(), source()),
                         render_wud_override(manifest(), source()))

    def test_inputs_are_never_mutated(self):
        doc, compose = manifest(), source()
        before = copy.deepcopy((doc, compose))
        render_wud_override(doc, compose)
        self.assertEqual((doc, compose), before)

    def test_original_custom_labels_remain_untouched(self):
        doc = source()
        result = build_wud_override(manifest(), doc)
        self.assertEqual(doc["services"]["web"]["labels"],
                         {"third.party": "user"})
        self.assertNotIn("third.party", result["services"]["web"]["labels"])

    def test_existing_true_mapping_labels_allowed(self):
        doc = source()
        doc["services"]["web"]["labels"].update({
            "wud.watch": "true", "wud.watch.digest": True,
        })
        self.assertEqual(len(build_wud_override(manifest(), doc)["services"]), 2)

    def test_existing_true_list_labels_allowed(self):
        doc = source()
        doc["services"]["web"]["labels"] = [
            "third.party=user", "wud.watch=true", "wud.watch.digest=true"]
        self.assertEqual(len(build_wud_override(manifest(), doc)["services"]), 2)

    def test_existing_false_watch_rejected(self):
        doc = source()
        doc["services"]["web"]["labels"]["wud.watch"] = "false"
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_existing_false_digest_rejected(self):
        doc = source()
        doc["services"]["db"]["labels"] = {"wud.watch.digest": False}
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_duplicate_list_labels_rejected(self):
        doc = source()
        doc["services"]["web"]["labels"] = [
            "wud.watch=true", "wud.watch=false"]
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_bad_labels_shape_rejected(self):
        doc = source()
        doc["services"]["web"]["labels"] = "wud.watch=true"
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_no_image_rejected(self):
        doc = source()
        doc["services"]["db"].pop("image")
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_build_only_rejected(self):
        doc = source()
        doc["services"]["db"] = {"build": "."}
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_interpolated_image_rejected(self):
        doc = source()
        doc["services"]["web"]["image"] = "$" + "{IMAGE}"
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_digest_image_accepted(self):
        doc = source()
        doc["services"]["db"]["image"] = "mariadb@sha256:" + "a" * 64
        self.assertEqual(len(build_wud_override(manifest(), doc)["services"]), 2)

    def test_disabled_wud_rejected(self):
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(False), source())

    def test_headless_compose_supported(self):
        self.assertEqual(len(build_wud_override(manifest(web=False), source())["services"]), 2)

    def test_missing_web_service_rejected(self):
        doc = source()
        del doc["services"]["web"]
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_invalid_manifest_rejected(self):
        with self.assertRaises(ManifestError):
            build_wud_override({}, source())

    def test_missing_services_rejected(self):
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), {})

    def test_invalid_service_identifier_rejected(self):
        doc = source()
        doc["services"]["bad/name"] = {"image": "alpine:3.22"}
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_invalid_service_mapping_rejected(self):
        doc = source()
        doc["services"]["db"] = None
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_include_rejected(self):
        doc = source()
        doc["include"] = ["other.yaml"]
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_extends_rejected(self):
        doc = source()
        doc["services"]["web"]["extends"] = "other"
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), doc)

    def test_user_override_layers_allow_existing_true_labels(self):
        layers = [
            {"services": {"web": {"labels": ["wud.watch=true"]}}},
            {"services": {"db": {"labels": {"wud.watch.digest": True}}}},
            {"services": {"web": {"image": "nginx:1.27"}}},
        ]
        expected = build_wud_override(manifest(), source())
        self.assertEqual(build_wud_override(
            manifest(), source(), source_overrides=layers), expected)
        self.assertEqual(yaml.safe_load(render_wud_override(
            manifest(), source(), source_overrides=layers)), expected)

    def test_user_override_false_watch_is_rejected(self):
        layer = {"services": {"web": {"labels": {"wud.watch": "false"}}}}
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), source(), source_overrides=[layer])

    def test_restore_override_false_digest_is_rejected(self):
        layer = {"services": {"db": {"labels": ["wud.watch.digest=false"]}}}
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), source(), source_overrides=[layer])

    def test_conflict_in_earlier_layer_is_not_hidden_by_later_true(self):
        layers = [
            {"services": {"web": {"labels": {"wud.watch": False}}}},
            {"services": {"web": {"labels": {"wud.watch": "true"}}}},
        ]
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), source(), source_overrides=layers)

    def test_bad_or_duplicate_override_labels_are_rejected(self):
        for labels in (["wud.watch=true", "wud.watch=false"],
                       "wud.watch=true"):
            with self.subTest(labels=labels), self.assertRaises(ManifestError):
                build_wud_override(manifest(), source(), source_overrides=[
                    {"services": {"web": {"labels": labels}}}])

    def test_new_override_only_service_is_rejected(self):
        with self.assertRaises(ManifestError):
            build_wud_override(manifest(), source(), source_overrides=[
                {"services": {"extra": {"image": "alpine:3.21"}}}])

    def test_invalid_override_documents_are_rejected(self):
        for layer in (None, [], {"include": ["other.yaml"]},
                      {"services": []},
                      {"services": {"web": {"extends": "base"}}}):
            with self.subTest(layer=layer), self.assertRaises(ManifestError):
                build_wud_override(manifest(), source(), source_overrides=[layer])

    def test_source_override_inputs_are_not_modified(self):
        source_doc = source()
        layers = [{"services": {"web": {"labels": ["wud.watch=true"]}}},
                  {"services": {"web": {"image": "nginx:1.27"}}}]
        before = copy.deepcopy((source_doc, layers))
        build_wud_override(manifest(), source_doc, source_overrides=layers)
        self.assertEqual((source_doc, layers), before)

    def test_no_filesystem_or_docker_calls(self):
        with patch("builtins.open", side_effect=AssertionError("opened file")), \
             patch("os.open", side_effect=AssertionError("opened file")), \
             patch("subprocess.run", side_effect=AssertionError("called Docker")):
            self.assertIn("wud.watch", render_wud_override(manifest(), source()))


if __name__ == "__main__":
    unittest.main()
