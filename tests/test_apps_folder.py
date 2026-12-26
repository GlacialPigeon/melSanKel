"""Applications from a folder: order, settings, findings, one failure never stops the others, a second run."""
import contextlib
import hashlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import app_drafts
import app_import
import app_registry
import apps_folder

COMPOSE = "services:\n  web:\n    image: nginx:1.27\n"
COMPOSE_VOLUMES = "services:\n  web:\n    image: nginx:1.27\n    volumes:\n      - ./data:/data\n"
COMPOSE_MISSING_ENV = "services:\n  web:\n    image: nginx:1.27\n    env_file: .env\n"


def make(folder, name, compose=COMPOSE, spec=None, extra=None):
    path = Path(folder) / name
    path.mkdir()
    (path / "compose.yaml").write_text(compose)
    if spec is not None:
        (path / "melsankel.yaml").write_text(spec)
    for filename, text in (extra or {}).items():
        (path / filename).write_text(text)
    return path


def tree_digest(path):
    return {str(item.relative_to(path)): hashlib.sha256(item.read_bytes()).hexdigest()
            for item in sorted(Path(path).rglob("*")) if item.is_file()}


class Discovery(unittest.TestCase):
    def test_order_by_order_then_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "b-app")
            make(tmp, "a-app")
            make(tmp, "first", spec="order: 1\n")
            (Path(tmp) / ".hidden").mkdir()
            (Path(tmp) / "readme.txt").write_text("not an app")
            apps, problems = apps_folder.discover(tmp)
            self.assertEqual([a.path.name for a in apps], ["first", "a-app", "b-app"])
            self.assertEqual(problems, [])

    def test_bad_settings_are_a_problem_of_that_folder_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "good")
            make(tmp, "unknown", spec="colour: red\n")
            make(tmp, "half", spec="service: web\n")
            make(tmp, "nolist", spec="accept_findings: yes\n")
            (Path(tmp) / "nocompose").mkdir()
            apps, problems = apps_folder.discover(tmp)
            self.assertEqual([a.path.name for a in apps], ["good"])
            self.assertEqual(sorted(p["app"] for p in problems), ["half", "nocompose", "nolist", "unknown"])
            self.assertTrue(all(p["status"] == "failed" for p in problems))

    def test_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "notes")
            app = apps_folder.discover(tmp)[0][0]
            self.assertEqual((app.name, app.slug, app.service, app.accept), ("notes", "notes", None, []))


class Apply(unittest.TestCase):
    def run_apply(self, folder, states=None, fail=()):
        states = {} if states is None else states
        calls = []

        def create(app, accepted):
            if app.slug in fail:
                raise RuntimeError("boom " + app.slug)
            calls.append(("create", app.slug, accepted))
            states[app.slug] = "saved"

        def prepare(app):
            calls.append(("prepare", app.slug))
            states[app.slug] = "prepared"

        def deploy(app):
            calls.append(("deploy", app.slug))
            states[app.slug] = "deployed"
            return app.slug + ".lab"

        results = apps_folder.apply(folder, state_of=states.get, preflight=app_import.deployment_preflight,
                                    create=create, prepare=prepare, deploy=deploy)
        return results, calls, states

    def test_two_apps_one_unaccepted_one_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "a-ok", spec="order: 1\n")
            make(tmp, "b-review", compose=COMPOSE_VOLUMES)                  # finding not accepted: stays prepared
            make(tmp, "c-broken", compose=COMPOSE_MISSING_ENV)              # blocker: missing .env
            make(tmp, "d-boom", spec="slug: boom\n")
            make(tmp, "e-ok")
            results, calls, _ = self.run_apply(tmp, fail={"boom"})
            by = {r["app"]: r for r in results}
            self.assertEqual(by["a-ok"]["status"], "installed")
            self.assertEqual(by["b-review"]["status"], "prepared")
            self.assertIn("web: uses volumes", by["b-review"]["findings"])
            self.assertEqual(by["c-broken"]["status"], "failed")
            self.assertIn("missing file", by["c-broken"]["reason"])
            self.assertEqual(by["d-boom"]["status"], "failed")
            self.assertEqual(by["e-ok"]["status"], "installed")          # the failures did not stop it
            self.assertFalse([call for call in calls if call[1] == "b-review"], "nothing is saved, so the next run can start it")
            self.assertEqual(apps_folder.exit_code(results), 2)

    def test_accepted_finding_installs(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "vol", compose=COMPOSE_VOLUMES, spec='accept_findings:\n  - "web: uses volumes"\n')
            results, calls, _ = self.run_apply(tmp)
            self.assertEqual(results[0]["status"], "installed")
            self.assertIn(("create", "vol", True), calls)
            self.assertEqual(apps_folder.exit_code(results), 0)

    def test_second_run_skips_what_is_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "one")
            make(tmp, "two")
            _, _, states = self.run_apply(tmp)
            results, calls, _ = self.run_apply(tmp, states=states)
            self.assertEqual([r["status"] for r in results], ["skipped", "skipped"])
            self.assertEqual(calls, [])

    def test_a_prepared_app_is_reported_again_not_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "vol", compose=COMPOSE_VOLUMES)
            _, _, states = self.run_apply(tmp)
            results, calls, _ = self.run_apply(tmp, states=states)
            self.assertEqual(results[0]["status"], "prepared")
            self.assertEqual(calls, [])

    def test_accepted_after_the_first_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = make(tmp, "vol", compose=COMPOSE_VOLUMES)
            _, _, states = self.run_apply(tmp)
            (folder / "melsankel.yaml").write_text('accept_findings:\n  - "web: uses volumes"\n')
            results, calls, _ = self.run_apply(tmp, states=states)
            self.assertEqual(results[0]["status"], "installed")
            self.assertEqual(calls, [("create", "vol", True), ("prepare", "vol"), ("deploy", "vol")])

    def test_the_table_has_the_problems_first(self):
        results = [{"app": "a", "status": "installed", "address": "https://a.x"}, {"app": "b", "status": "skipped", "reason": "it is installed already"},
                   {"app": "c", "status": "prepared", "findings": ["web: uses volumes", "web: uses devices"]}, {"app": "d", "status": "failed", "reason": "boom"}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.dict(os.environ, {"COLUMNS": "80"}):
            apps_folder.show(results)
            apps_folder.show([])
        text = out.getvalue()
        self.assertIn("""
  FAILED       d  boom
  NOT STARTED  c  web: uses volumes
                  web: uses devices
  OK           a  https://a.x
  SKIPPED      b  it is installed already

  To start c, read the lines beside it""", text)
        self.assertNotIn("(high risk)", text)
        self.assertIn("There is no application in this folder.", text)

    def test_two_folders_with_one_identifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "a", spec="slug: same\n")
            make(tmp, "b", spec="slug: same\n")
            results, _, _ = self.run_apply(tmp)
            self.assertEqual([r["status"] for r in results], ["installed", "failed"])


class RealDrafts(unittest.TestCase):
    """The folder is copied into the draft; the original files are not touched."""

    def test_original_files_stay_the_same(self):
        with tempfile.TemporaryDirectory() as source_tmp, tempfile.TemporaryDirectory() as stacks_tmp:
            folder = make(source_tmp, "notes", compose=COMPOSE_MISSING_ENV.replace(".env", "app.env"),
                          extra={"app.env": "A=1\n", "config.txt": "x\n"})
            before = tree_digest(folder)
            stacks = Path(stacks_tmp)
            (stacks / "_lab").mkdir()
            (stacks / "_lab" / "apps.json").write_text("[]")
            app = apps_folder.discover(source_tmp)[0][0]
            result = app_drafts.create_compose(stacks, app.compose, app.name, app.slug, "lab.duckdns.org",
                                               include_folder=True, accept_review=True)
            self.assertEqual(tree_digest(folder), before)
            draft = Path(result["path"])
            self.assertTrue((draft / "app.env").is_file() and (draft / "config.txt").is_file())
            self.assertEqual([r["entry"]["slug"] for r in app_registry.read_user_apps(stacks)], ["notes"])



class BackupSection(unittest.TestCase):
    """`backup:` of melsankel.yaml: include and exclude (4.2)."""

    def spec(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            make(tmp, "app", spec=text)
            apps, problems = apps_folder.discover(tmp)
            return (apps[0] if apps else None), problems

    def test_exclude_reaches_the_application(self):
        app, problems = self.spec("backup:\n  exclude:\n    - downloads\n    - cache/\n")
        self.assertEqual(problems, [])
        self.assertEqual(app.backup_exclude, ["cache", "downloads"])
        self.assertIsNone(app.integrations)

    def test_include_false_turns_the_integration_off(self):
        app, _ = self.spec("backup:\n  include: false\n")
        self.assertEqual(app.integrations, {"backup": False})

    def test_nothing_set_means_everything(self):
        app, _ = self.spec("name: Plain\n")
        self.assertEqual(app.backup_exclude, [])
        self.assertIsNone(app.integrations)

    def test_bad_settings_are_a_problem_of_that_folder(self):
        for text, word in (("backup:\n  exclude: data\n", "list"),
                           ("backup:\n  exclude: ['../x']\n", "inside the application folder"),
                           ("backup:\n  exclude: ['data/*']\n", "wildcard"),
                           ("backup:\n  include: maybe\n", "true or false"),
                           ("backup:\n  keep: true\n", "unknown keys"),
                           ("backup:\n  include: false\n  exclude: [data]\n", "not in the backup"),
                           ("backup: all\n", "include")):
            with self.subTest(text=text):
                app, problems = self.spec(text)
                self.assertIsNone(app)
                self.assertIn(word, problems[0]["reason"])

    def test_the_group_and_the_icon_on_homepage(self):
        app, problems = self.spec("group: Documents\nicon: paperless-ngx\n")
        self.assertEqual((app.homepage, problems), ({"group": "Documents", "icon": "paperless-ngx"}, []))
        self.assertEqual(self.spec("name: Plain\n")[0].homepage, {})
        self.assertEqual(self.spec("icon: Paperless ngx\n")[0].homepage, {"icon": "paperless-ngx"})
        self.assertIn("icon", str(self.spec("icon: https://x.org/a.png\n")[1]))
        self.assertEqual(self.spec("description: Files and photos\n")[0].homepage, {"description": "Files and photos"})
        self.assertIn("at most 80 characters", str(self.spec("description: " + "x" * 81 + "\n")[1]))


if __name__ == "__main__":
    unittest.main()
