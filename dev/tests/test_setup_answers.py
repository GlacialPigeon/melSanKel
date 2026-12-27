"""The first setup with prepared answers: the same result as typing, `--save-answers` and the staging mode."""
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "dev/tests"))
import answers
import catalogue
import dhcp_probe
import host_storage
import setup_config as s
from _sample_config import sample_config  # noqa: F401  (a complete configuration for the catalogue)

FOUND = {
    "system": {"username": "testuser", "uid": 1101, "gid": 1102, "hostname": "lab-node", "timezone": "Etc/UTC",
               "architecture": "aarch64", "os_id": "debian", "os_version": "13", "os_family": "debian",
               "os_codename": "trixie", "os_support": "supported"},
    "network": {"interface": "eth0", "host_ip": "192.0.2.20", "gateway": "192.0.2.1", "stable_ip": "router"},
    "diagnostics": {"model": "Raspberry Pi 4"},
    "support": {"status": "supported", "family": "debian", "codename": "trixie", "label": "Debian GNU/Linux 13 (trixie)",
                "found": "Debian 13 on arm64", "architecture": "arm64"},
}


dhcp_probe._PRESENT["eth0"] = True  # nothing is asked on the network of the machine that runs the tests


def run_setup(target, typed=()):
    with mock.patch.object(s.sys.stdin, "isatty", return_value=True), mock.patch.object(s, "ensure_tools"), mock.patch.object(s, "_require_clean_host"), \
         mock.patch("static_ip.detect_system", return_value="netplan"), mock.patch("host_checks.memory_total", return_value=4 * 1024 ** 3), \
         mock.patch.object(s, "detect", side_effect=lambda: deepcopy(FOUND)), \
         mock.patch.object(host_storage, "choose", return_value=("/opt/stacks", {})), \
         mock.patch("builtins.input", side_effect=list(typed)):
        return s.setup(target)


class SetupWithAnswers(unittest.TestCase):
    def setUp(self):
        answers.reset()
        os.environ.pop(answers.ENV_SAVE, None)

    def tearDown(self):
        answers.reset()
        os.environ.pop(answers.ENV_SAVE, None)

    def test_answers_replace_typing_and_staging_is_saved(self):
        answers.install(answers.Store({"provider": "duckdns", "domain": "lab.duckdns.org", "access": "none", "stable_ip": "installer", "channel": "both", "extras": "paperless", "paperless_languages": "Slovenian",
                                       "images": "latest", "tls": "staging"}))
        with tempfile.TemporaryDirectory() as tmp:
            config = run_setup(Path(tmp) / "private/config.toml")  # no input: asking would fail
            self.assertEqual(config["domain"]["name"], "lab.duckdns.org")
            self.assertEqual(config["network"]["stable_ip"], "installer")
            self.assertEqual((config["notifications"]["channel"], config["images"]["mode"], config["tls"]["mode"]),
                             ("both", "latest", "staging"))
            self.assertEqual(config["extras"], {"services": "paperless", "paperless_languages": "slv"})
            self.assertEqual(s.load(Path(tmp) / "private/config.toml"), config)

    def test_a_partial_file_asks_the_rest(self):
        answers.install(answers.Store({"provider": "duckdns", "domain": "lab.duckdns.org", "access": "none", "channel": "ntfy"}))
        with tempfile.TemporaryDirectory() as tmp:
            config = run_setup(Path(tmp) / "private/config.toml", typed=["1", "4", "1"])  # server address, extras, versions
            self.assertEqual((config["network"]["stable_ip"], config["images"]["mode"]), ("router", "verified"))

    def test_a_wrong_domain_stops_with_the_key(self):
        answers.install(answers.Store({"provider": "duckdns", "domain": "example.com"}))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(answers.AnswerError) as error:
                run_setup(Path(tmp) / "private/config.toml")
            self.assertIn("domain:", str(error.exception))

    def test_default_tls_is_production(self):
        answers.install(answers.Store({"provider": "duckdns", "domain": "lab.duckdns.org", "access": "none", "stable_ip": "router", "channel": "ntfy", "extras": "none", "images": "verified"}))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run_setup(Path(tmp) / "private/config.toml")["tls"]["mode"], "production")

    def test_typed_run_saved_then_replayed_gives_the_same_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "used.yaml"
            os.environ[answers.ENV_SAVE] = str(saved)
            first = run_setup(Path(tmp) / "one/config.toml", typed=["2", "lab.duckdns.org", "1", "2", "", "3", "2", "eng, German", "2"])
            replay = answers.load_answers(saved)
            self.assertEqual((replay["provider"], replay["domain"]), ("duckdns", "lab.duckdns.org"))
            self.assertEqual((replay["stable_ip"], replay["channel"], replay["images"]), ("installer", "both", "latest"))
            os.environ.pop(answers.ENV_SAVE)
            answers.install(answers.Store(replay))
            second = run_setup(Path(tmp) / "two/config.toml")
            for key in ("domain", "access", "network", "notifications", "images", "tls"):
                self.assertEqual(first[key], second[key], key)


class Staging(unittest.TestCase):
    def build(self, mode):
        config = sample_config()
        config["tls"] = {"mode": mode}
        catalogue.configure(config)
        return next(app for app in catalogue.build() if app.slug == "nginx-proxy-manager")

    def test_staging_sets_the_npm_variable_and_production_does_not(self):
        try:
            self.assertEqual(self.build("staging").env.get("LE_STAGING"), "true")
            self.assertNotIn("LE_STAGING", self.build("production").env)
        finally:
            catalogue.TLS = "production"

    def test_unknown_mode_is_refused(self):
        config = sample_config()
        config["tls"] = {"mode": "pretend"}
        with self.assertRaises(ValueError):
            s.validate(config)


if __name__ == "__main__":
    unittest.main()
