"""mlsk uninstall and the applications added through the App Manager (4.9): one question, folders stay by default."""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_engine
import uninstall
import uninstall_apps
import change_journal as journal


def apps(*specs):
    return [{"slug": slug, "name": name, "state": state} for slug, name, state in specs]


class Question(unittest.TestCase):
    def ask(self, listed, answer, typed):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            result = uninstall_apps.ask_data(listed, lambda: answer, lambda name: typed.get(name, ""))
        return result, out.getvalue()

    BLOG = apps(("blog", "Blog", "deployed"), ("docs", "Docs", "prepared"))

    def test_nothing_is_asked_without_applications(self):
        result, out = self.ask([], "2", {})
        self.assertEqual((result, out), (set(), ""))

    def test_the_default_keeps_everything(self):
        for answer in ("1", "", "x"):
            self.assertEqual(self.ask(self.BLOG, answer, {"Blog": "Blog"})[0], set())

    def test_deleting_needs_each_name_typed(self):
        result, out = self.ask(self.BLOG, "2", {"Blog": "Blog", "Docs": "docs"})
        self.assertEqual(result, {"blog"})
        self.assertIn("Docs stays, its name was not typed.", out)

    def test_the_question_has_two_answers(self):
        _, out = self.ask(self.BLOG, "1", {})
        self.assertIn("[1] Keep them (recommended)", out)
        self.assertIn("[2] Delete them, each one after I type its name", out)


class FakeEngine:
    EngineError = app_engine.EngineError

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail or {}

    def remove(self, root, slug, host, *, delete_data=False, confirm=None):
        self.calls.append((slug, delete_data, confirm() if delete_data else None))
        if slug in self.fail:
            raise app_engine.EngineError(self.fail[slug])
        return {"warnings": ["w"] if delete_data else [], "deleted": delete_data}


class Removal(unittest.TestCase):
    LISTED = apps(("blog", "Blog", "deployed"), ("docs", "Docs", "prepared"), ("wiki", "Wiki", "deployed"))

    def run_all(self, delete, engine, host=object()):
        with patch.object(uninstall_apps, "app_engine", engine):
            return uninstall_apps.remove_all(Path("/stacks"), self.LISTED, delete, host=host, lock=contextlib.nullcontext)

    def test_by_default_running_ones_are_stopped_and_data_stays(self):
        engine = FakeEngine()
        results = self.run_all(set(), engine)
        self.assertEqual([(r["app"], r["status"]) for r in results],
                         [("blog", "STOPPED"), ("docs", "KEPT"), ("wiki", "STOPPED")])
        self.assertEqual(engine.calls, [("blog", False, None), ("wiki", False, None)])

    def test_chosen_ones_are_deleted_with_their_name_as_confirmation(self):
        engine = FakeEngine()
        results = self.run_all({"docs", "wiki"}, engine)
        self.assertEqual([r["status"] for r in results], ["STOPPED", "REMOVED_WITH_DATA", "REMOVED_WITH_DATA"])
        self.assertEqual(engine.calls, [("blog", False, None), ("docs", True, "Docs"), ("wiki", True, "Wiki")])
        self.assertEqual(results[1]["detail"], "w")

    def test_the_first_failure_stops_the_rest_and_says_why(self):
        engine = FakeEngine(fail={"blog": "Blog has an unfinished operation."})
        results = self.run_all(set(), engine)
        self.assertEqual([r["status"] for r in results], ["FAILED"])
        self.assertIn("unfinished operation", results[0]["detail"])
        self.assertEqual(len(engine.calls), 1)

    def test_the_machine_is_made_only_when_something_has_to_be_done(self):
        listed = apps(("docs", "Docs", "prepared"))
        with patch.object(uninstall_apps, "default_host", side_effect=AssertionError("no machine needed")):
            results = uninstall_apps.remove_all(Path("/stacks"), listed, set(), lock=contextlib.nullcontext)
        self.assertEqual(results[0]["status"], "KEPT")

    def test_no_applications_no_lock(self):
        def lock():
            raise AssertionError("no lock for nothing")
        self.assertEqual(uninstall_apps.remove_all(Path("/stacks"), [], set(), lock=lock), [])


class Note(unittest.TestCase):
    def test_kept_folders_get_the_adopt_hint(self):
        listed = apps(("blog", "Blog", "deployed"), ("docs", "Docs", "prepared"))
        note = uninstall_apps.reuse_note(Path("/opt/stacks"), listed, {"docs"})
        self.assertIn("Your applications: Blog is still in /opt/stacks.", note)
        self.assertIn("mlsk app adopt NAME", note)
        self.assertNotIn("Docs", note)

    def test_nothing_kept_no_hint(self):
        self.assertIsNone(uninstall_apps.reuse_note(Path("/opt/stacks"), apps(("a", "A", "deployed")), {"a"}))
        self.assertIsNone(uninstall_apps.reuse_note(Path("/opt/stacks"), [], set()))


class InTheRemoval(unittest.TestCase):
    """uninstall.remove: applications first, one question after the host name, a failure stops before the core is touched."""

    def run_remove(self, results_of_apps, delete=frozenset()):
        order = []
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(uninstall.os, "geteuid", return_value=0), \
             patch.object(uninstall, "load", return_value={"paths": {"stacks_dir": temp}, "storage": {}}), \
             patch.object(uninstall, "_storage_availability", return_value=(True, "")), \
             patch.object(uninstall, "describe", return_value={
                 "tracked_directories": [], "backup_path": "", "remote_backups": [], "compose_projects": [], "apps": [],
                 "user_app_list": apps(("blog", "Blog", "deployed")), "tracked_file_changes": [], "managed_network": False,
                 "storage_available": True, "host_name": "pi", "dns_stops": False,
                 "docker": {"ours": False, "foreign": 0, "objects": {"available": False}}}), \
             patch.object(uninstall, "_confirm", side_effect=lambda details: order.append("confirm")), \
             patch.object(uninstall_apps, "ask_data", side_effect=lambda listed, pick, name: order.append("question") or set(delete)), \
             patch.object(uninstall_apps, "remove_all", side_effect=lambda root, listed, chosen: order.append("apps") or results_of_apps), \
             patch.object(uninstall, "_run", side_effect=lambda args: order.append("docker") or (True, "")), \
             patch.object(uninstall, "undo_host", return_value=[]), \
             patch.object(uninstall, "_storage_availability", return_value=(True, "")), \
             patch.object(uninstall, "_owned_directories", return_value=[]), \
             patch.object(journal, "_events", return_value=[]), \
             patch.object(journal, "restore_files", return_value=[]), \
             patch.object(journal, "record_full_uninstall"), \
             patch.object(uninstall, "_bitwarden_logout", return_value=[]), \
             patch.object(uninstall, "_remove_bitwarden_data", return_value=[]), \
             patch.object(uninstall, "manual_actions", return_value=[]), \
             patch.object(uninstall, "_record_full_uninstall_if_complete"), \
             contextlib.redirect_stdout(io.StringIO()):
            result = uninstall.remove(json_output=True)
        return result, order

    def test_the_order_is_host_name_then_the_question_then_the_applications(self):
        result, order = self.run_remove([{"app": "blog", "status": "STOPPED", "detail": ""}])
        self.assertEqual(order[:3], ["confirm", "question", "apps"])
        self.assertEqual(result["status"], "COMPLETE")
        self.assertTrue(any("mlsk app adopt NAME" in item.get("detail", "") for item in result["results"]))
        self.assertTrue(any(item.get("app") == "blog" and item["status"] == "STOPPED" for item in result["results"]))

    def test_deleted_data_means_no_hint(self):
        result, _ = self.run_remove([{"app": "blog", "status": "REMOVED_WITH_DATA", "detail": ""}], delete={"blog"})
        self.assertEqual(result["status"], "COMPLETE")
        self.assertFalse(any("adopt" in item.get("detail", "") for item in result["results"]))

    def test_a_failed_application_stops_everything_else(self):
        result, order = self.run_remove([{"app": "blog", "status": "FAILED", "detail": "unfinished"}])
        self.assertEqual(result["status"], "INCOMPLETE")
        self.assertNotIn("docker", order)


if __name__ == "__main__":
    unittest.main()
