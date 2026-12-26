"""Risky Compose settings are findings: privileged, the Docker socket, pid/ipc host, cap_add, devices, security_opt (4.6)."""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import app_import
import app_review
import app_risk
import app_wizard
import apps_folder


def service(**settings):
    return {"services": {"web": {"image": "nginx:1.27", **settings}}}


class Findings(unittest.TestCase):
    def names(self, **settings):
        return app_risk.findings(service(**settings))

    def test_a_plain_service_has_none(self):
        self.assertEqual(self.names(), [])
        self.assertEqual(self.names(privileged=False, cap_drop=["ALL"]), [])

    def test_high_risk_settings(self):
        cases = {
            "privileged": {"privileged": True},
            "socket": {"volumes": ["/var/run/docker.sock:/var/run/docker.sock"]},
            "socket (long form)": {"volumes": [{"type": "bind", "source": "/run/docker.sock", "target": "/s"}]},
            "pid": {"pid": "host"},
            "ipc": {"ipc": "host"},
            "cap": {"cap_add": ["SYS_ADMIN"]},
            "cap all": {"cap_add": ["CAP_ALL"]},
            "unconfined": {"security_opt": ["seccomp=unconfined"]},
        }
        for label, settings in cases.items():
            with self.subTest(label):
                found = self.names(**settings)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(app_risk.is_high(found[0]), found)
                self.assertTrue(found[0].startswith("web: "))

    def test_normal_risk_settings(self):
        for settings, text in (({"cap_add": ["NET_BIND_SERVICE"]}, "web: uses cap_add"),
                               ({"devices": ["/dev/dri:/dev/dri"]}, "web: uses devices"),
                               ({"security_opt": ["no-new-privileges:true"]}, "web: uses security_opt"),
                               ({"network_mode": "host"}, "web: uses network_mode: host")):
            with self.subTest(text):
                self.assertEqual(self.names(**settings), [text])

    def test_a_normal_volume_is_not_a_socket(self):
        self.assertEqual(self.names(volumes=["./data:/data"]), [])

    def test_high_picks_only_the_marked_ones(self):
        found = self.names(privileged=True, devices=["/dev/x:/dev/x"])
        self.assertEqual(len(app_risk.high(found)), 1)

    def test_the_setting_behind_it_is_shown(self):
        compose = service(devices=["/dev/dri:/dev/dri"], cap_add=["NET_ADMIN"], security_opt=["seccomp:unconfined"],
                          volumes=["/var/run/docker.sock:/var/run/docker.sock", {"type": "bind", "source": "./b", "target": "/b"}])
        found = app_import.dependency_report(compose)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            app_review.show_high(compose, found)
            app_review.show_other(compose, found)
        self.assertEqual(output.getvalue(), """\
    web  can control Docker through its socket
         turns off a security profile (security_opt)
         security_opt: seccomp:unconfined
    web  volumes: /var/run/docker.sock:/var/run/docker.sock
         volumes: ./b:/b
         cap_add: NET_ADMIN
         devices: /dev/dri:/dev/dri
""")


class InTheDependencyCheck(unittest.TestCase):
    def test_the_report_and_the_preflight_carry_them(self):
        compose = service(privileged=True)
        self.assertIn("web: runs privileged (high risk)", app_import.dependency_report(compose))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "compose.yaml"
            path.write_text("services:\n  web:\n    image: nginx:1.27\n    privileged: true\n    pid: host\n")
            checked = app_import.deployment_preflight(path)
        self.assertTrue(checked["requires_review"])
        self.assertIn("web: runs privileged (high risk)", checked["findings"])
        self.assertIn("web: shares the host process space (pid: host) (high risk)", checked["findings"])

    def test_an_override_file_cannot_hide_a_risk(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n")
            (Path(tmp) / "compose.override.yaml").write_text("services:\n  web:\n    privileged: true\n")
            checked = app_import.deployment_preflight(Path(tmp) / "compose.yaml")
        self.assertIn("web: runs privileged (high risk)", checked["findings"])


class InTheWizard(unittest.TestCase):
    def collect(self, compose, choices):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "compose.yaml").write_text(compose)
            with patch.object(app_wizard, "choice", side_effect=choices), \
                 patch.object(app_wizard, "ask", side_effect=("Example", "example", directory)), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                return app_wizard.collect(), output.getvalue()

    RISKY = "services:\n  web:\n    image: nginx:1.27\n    privileged: true\n"

    def test_high_risk_has_its_own_question_and_cancel_stops(self):
        # source=folder, high risk: cancel (the only finding, so there is no other question before it)
        result, output = self.collect(self.RISKY, ("2", "1"))
        self.assertEqual(result, {"cancelled": True})
        self.assertIn("HIGH RISK", output)
        self.assertIn("    web  runs privileged\n", output)

    def test_after_the_second_confirmation_the_review_is_accepted(self):
        # source, I understand, web=no, integrations=all, backup=everything, add
        result, _ = self.collect(self.RISKY, ("2", "2", "2", "1", "1", "1"))
        self.assertTrue(result["accept_review"])

    def test_a_normal_and_a_high_risk_finding_are_two_questions(self):
        both = self.RISKY + "    devices: ['/dev/a:/dev/a']\n"
        self.assertEqual(self.collect(both, ("2", "2"))[0], {"cancelled": True})       # the normal one refused
        self.assertEqual(self.collect(both, ("2", "1", "1"))[0], {"cancelled": True})  # the high risk refused
        self.assertTrue(self.collect(both, ("2", "1", "2", "2", "1", "1", "1"))[0]["accept_review"])

    def test_a_normal_finding_has_no_second_question(self):
        _, output = self.collect("services:\n  web:\n    image: nginx:1.27\n    devices: ['/dev/a:/dev/a']\n",
                                 ("2", "1", "2", "1", "1", "1"))
        self.assertNotIn("HIGH RISK", output)


class InTheFolderApply(unittest.TestCase):
    def run_apply(self, spec):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "risky"
            app.mkdir()
            (app / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n    privileged: true\n")
            if spec:
                (app / "melsankel.yaml").write_text(spec)
            from app_import import deployment_preflight
            return apps_folder.apply(tmp, state_of=lambda slug: None, preflight=deployment_preflight,
                                     create=lambda *a: None, prepare=lambda a: None, deploy=lambda a: "ok")

    def test_without_the_exact_name_the_app_is_not_started_with_a_clear_reason(self):
        result = self.run_apply(None)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            apps_folder.show(result)
        self.assertIn("NOT STARTED  risky  web: runs privileged (high risk)", output.getvalue())
        self.assertIn("only if you fully trust the application", " ".join(output.getvalue().split()))
        result = result[0]
        self.assertEqual(result["status"], "prepared")
        self.assertEqual(result["findings"], ["web: runs privileged (high risk)"])

    def test_with_the_exact_name_it_is_installed(self):
        result = self.run_apply('accept_findings:\n  - "web: runs privileged (high risk)"\n')[0]
        self.assertEqual(result["status"], "installed")


if __name__ == "__main__":
    unittest.main()
