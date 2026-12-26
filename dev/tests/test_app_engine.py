"""Deploy, remove and recover of user applications, with a fake machine."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_engine
import app_registry
import app_transaction as journal
import catalogue
from _sample_config import sample_config


def manifest(slug="demo", name="Demo", web=True, **integrations):
    doc = {"schema_version": 1, "app": {"name": name, "slug": slug},
           "source": {"type": "compose", "file": "compose.yaml"},
           "web": {"enabled": True, "service": "app", "port": 8080, "subdomain": slug} if web else {"enabled": False}}
    if not web:
        integrations.update(npm=False, dns=False, https=False, homepage=False, kuma=False)
    if integrations:
        doc["integrations"] = integrations
    return doc


class FakeHost:
    def __init__(self):
        self.calls, self.running, self.proxies, self.pages = [], False, {}, set()
        self.fail = {}
        self.existing_containers = []
        self.dns = True
        self.homepage_status = "updated"
        self.sync_certificate = 7

    def _call(self, name, *args, **kw):
        self.calls.append(name)
        if name in self.fail:
            raise self.fail[name]

    def containers(self, slug):
        return list(self.existing_containers)

    def container_names(self, slug):
        return ["mlsk-" + slug + "-app-1"] if self.running else []

    def start(self, slug):
        self._call("start")
        self.running = True

    lines = []

    def last_lines(self, slug):
        assert self.running is not None, "asked before the containers are gone"
        self.calls.append("last_lines")
        return self.lines

    def is_running(self, slug):
        return self.running

    def down(self, slug, volumes=False):
        self._call("down")
        self.calls.append("volumes" if volumes else "keep-volumes")
        self.running = False

    def dns_resolves(self, hostname):
        return self.dns

    def proxy_host(self, hostname):
        return self.proxies.get(hostname)

    def proxy_sync(self):
        self._call("proxy_sync")
        for hostname in list(self.pending):
            self.proxies[hostname] = {"id": len(self.proxies) + 1, "forward_host": self.pending[hostname],
                                      "certificate_id": self.sync_certificate}

    pending = {}

    def delete_proxy_host(self, ident):
        self._call("delete_proxy")
        for key, value in list(self.proxies.items()):
            if value["id"] == ident:
                del self.proxies[key]

    def homepage_has(self, slug):
        return slug in self.pages

    def homepage_sync(self):
        self._call("homepage_sync")
        if self.homepage_status == "refused":
            return "refused", "services.yaml is not valid YAML", []
        self.pages.add("demo")
        return self.homepage_status, "", ["demo"]

    def homepage_remove(self, slug):
        self._call("homepage_remove")
        self.pages.discard(slug)

    def monitor(self, slug, active):
        self.calls.append("monitor-on" if active else "monitor-off")

    monitor_deleted = True

    def delete_monitor(self, slug):
        self._call("delete_monitor")
        return self.monitor_deleted


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-engine-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        catalogue.render(self.root, permissions=False, config=sample_config())
        self.domain = sample_config()["domain"]["name"]
        (self.root / "autokuma" / "monitors").mkdir(parents=True, exist_ok=True)
        self.host = FakeHost()

    def prepare(self, slug="demo", **kw):
        app_registry.register(self.root, manifest(slug, **kw), self.domain)
        folder = self.root / slug
        folder.mkdir()
        (folder / "compose.yaml").write_text("services:\n  app:\n    image: ghcr.io/example/app:1.2.3\n")
        (folder / "compose.melsankel.yaml").write_text("services: {}\n")
        (folder / "data.txt").write_text("keep me")
        app_registry.set_deployment(self.root, slug, "prepared")
        self.host.pending = {slug + "." + self.domain: "mlsk-" + slug + "-app-1"}

    def state(self, slug="demo"):
        return [a for a in json.loads((self.root / "_lab/apps.json").read_text()) if a["slug"] == slug]

    def monitor_file(self, slug="demo"):
        return self.root / "autokuma" / "monitors" / (slug + ".json")


class LastLines(Base):
    """An application that does not stay up: what it said is read before its containers are removed."""

    def failed(self, *, error=None, running=False, lines=()):
        self.prepare()
        self.host.lines = list(lines)

        def start(slug):
            self.host.calls.append("start")
            self.host.running = running
            if error:
                raise error
        self.host.start = start
        with self.assertRaises(app_engine.EngineError) as caught:
            app_engine.deploy(self.root, "demo", self.host)
        self.assertLess(self.host.calls.index("last_lines"), self.host.calls.index("down"))
        self.assertEqual(self.state()[0]["deployment"], "prepared")
        return caught.exception

    def test_it_stops_again(self):
        found = self.failed(error=RuntimeError("Starting Demo failed.\ncontainer exited (1)"), lines=["Error: DB_HOST is not set"])
        self.assertEqual(found.reason(), ["Demo could not be started. What was started is undone, its folder stays.",
                                          "Demo started, but stopped again. Check its settings in compose.yaml and .env.",
                                          "Its last lines:", "", "  Error: DB_HOST is not set"])

    def test_it_runs_but_never_gets_ready(self):
        found = self.failed(error=RuntimeError("container is unhealthy"), running=True, lines=["waiting for the database"])
        self.assertIn("Demo started, but it is not ready. Check its settings", found.reason()[1])

    def test_without_a_word_from_it_the_answer_of_docker_is_the_reason(self):
        found = self.failed(error=RuntimeError("Starting Demo failed.\nport is already allocated"))
        self.assertEqual(found.reason()[1:], ["Starting Demo failed.", "port is already allocated"])
        self.assertEqual(found.log, [])

    def test_it_ends_without_an_error_and_without_a_word(self):
        self.assertEqual(self.failed().reason()[1], "Demo started, but stopped again. Check its settings in compose.yaml and .env.")


class DeployTests(Base):
    def test_happy_path_deploys_every_integration_in_order(self):
        self.prepare()
        result = app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(self.state()[0]["deployment"], "deployed")
        self.assertEqual(journal.read(self.root, "demo")["status"], "completed")
        self.assertEqual(json.loads(self.monitor_file().read_text())["active"], False)
        self.assertEqual(self.host.calls[:2], ["start", "proxy_sync"])
        self.assertIn("homepage_sync", self.host.calls)
        self.assertIn("demo." + self.domain, self.host.proxies)

    def test_user_files_are_never_touched(self):
        self.prepare()
        before = (self.root / "demo" / "compose.yaml").read_bytes()
        app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual((self.root / "demo" / "compose.yaml").read_bytes(), before)
        self.assertEqual((self.root / "demo" / "data.txt").read_text(), "keep me")

    def test_refuses_saved_and_deployed_applications(self):
        app_registry.register(self.root, manifest(), self.domain)
        with self.assertRaisesRegex(app_engine.EngineError, "not prepared yet"):
            app_engine.deploy(self.root, "demo", self.host)
        app_registry.set_deployment(self.root, "demo", "prepared")
        (self.root / "demo").mkdir()
        (self.root / "demo" / "compose.yaml").write_text("services: {}\n")
        (self.root / "demo" / "compose.melsankel.yaml").write_text("services: {}\n")
        self.host.pending = {"demo." + self.domain: "mlsk-demo-app-1"}
        app_engine.deploy(self.root, "demo", self.host)
        with self.assertRaisesRegex(app_engine.EngineError, "installed already"):
            app_engine.deploy(self.root, "demo", self.host)

    def test_refuses_existing_containers_and_foreign_proxy_host(self):
        self.prepare()
        self.host.existing_containers = ["abc"]
        with self.assertRaisesRegex(app_engine.EngineError, "already has containers"):
            app_engine.deploy(self.root, "demo", self.host)
        self.host.existing_containers = []
        self.host.proxies["demo." + self.domain] = {"id": 3, "forward_host": "someone-else", "certificate_id": 1}
        with self.assertRaisesRegex(app_engine.EngineError, "already used in Nginx Proxy Manager"):
            app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(self.state()[0]["deployment"], "prepared")
        self.assertIsNone(journal.read(self.root, "demo"))

    def test_refuses_while_an_operation_is_unfinished(self):
        self.prepare()
        journal.begin(self.root, "demo")
        with self.assertRaisesRegex(app_engine.EngineError, "was interrupted"):
            app_engine.deploy(self.root, "demo", self.host)

    def test_failed_start_undoes_everything_it_created(self):
        self.prepare()
        self.host.fail["start"] = RuntimeError("boom")
        with self.assertRaisesRegex(app_engine.EngineError, "undone"):
            app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(self.state()[0]["deployment"], "prepared")
        self.assertFalse(self.monitor_file().exists())
        self.assertEqual(journal.read(self.root, "demo")["status"], "rolled-back")
        self.assertIn("down", self.host.calls)
        self.assertEqual((self.root / "demo" / "data.txt").read_text(), "keep me")

    def test_late_failure_removes_the_proxy_host_it_made_and_the_homepage_entry(self):
        self.prepare()
        self.host.sync_certificate = None
        with self.assertRaisesRegex(app_engine.EngineError, "no certificate"):
            app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(self.host.proxies, {})
        self.assertEqual(self.state()[0]["deployment"], "prepared")

    def test_a_proxy_host_that_was_already_ours_survives_a_failed_deploy(self):
        self.prepare()
        self.host.proxies["demo." + self.domain] = {"id": 9, "forward_host": "mlsk-demo-app-1", "certificate_id": 1}
        self.host.fail["start"] = RuntimeError("boom")
        with self.assertRaises(app_engine.EngineError):
            app_engine.deploy(self.root, "demo", self.host)
        self.assertIn("demo." + self.domain, self.host.proxies)

    def test_dns_that_does_not_resolve_fails_and_rolls_back(self):
        self.prepare()
        self.host.dns = False
        with self.assertRaisesRegex(app_engine.EngineError, "does not resolve"):
            app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(self.state()[0]["deployment"], "prepared")

    def test_refused_homepage_is_a_warning_not_a_failure(self):
        self.prepare()
        self.host.homepage_status = "refused"
        result = app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(self.state()[0]["deployment"], "deployed")
        self.assertIn("Homepage has no link to it, its page was left as it is", result["warnings"][0])

    def test_headless_application_has_no_monitor_and_says_so(self):
        self.prepare(web=False)
        result = app_engine.deploy(self.root, "demo", self.host)
        self.assertFalse(self.monitor_file().exists())
        self.assertNotIn("proxy_sync", self.host.calls)
        self.assertIn("mlsk watch", result["warnings"][0])

    def test_failed_undo_leaves_the_journal_for_recovery(self):
        self.prepare()
        self.host.fail["start"] = RuntimeError("boom")
        self.host.fail["down"] = RuntimeError("docker is gone")
        with self.assertRaises(app_engine.EngineError) as stop:
            app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(stop.exception.commands, ("sudo mlsk app recover demo",))
        self.assertEqual(journal.read(self.root, "demo")["status"], "needs-recovery")
        del self.host.fail["down"]
        done = app_engine.recover(self.root, "demo", self.host)
        self.assertIn("started", done)
        self.assertEqual(journal.read(self.root, "demo")["status"], "rolled-back")
        self.assertEqual(self.state()[0]["deployment"], "prepared")
        self.assertFalse(self.monitor_file().exists())

    def test_recover_without_an_operation_says_so(self):
        self.prepare()
        with self.assertRaisesRegex(app_engine.EngineError, "nothing to undo"):
            app_engine.recover(self.root, "demo", self.host)


class RemoveTests(Base):
    def deployed(self):
        self.prepare()
        app_engine.deploy(self.root, "demo", self.host)
        self.host.calls.clear()

    def test_remove_keeps_folder_and_data_and_returns_to_prepared(self):
        self.deployed()
        result = app_engine.remove(self.root, "demo", self.host)
        self.assertFalse(result["deleted"])
        self.assertEqual(self.state()[0]["deployment"], "prepared")
        self.assertEqual((self.root / "demo" / "data.txt").read_text(), "keep me")
        self.assertIn("keep-volumes", self.host.calls)
        self.assertEqual(self.host.proxies, {})
        self.assertNotIn("demo", self.host.pages)
        # The monitor goes too: a file that stays refused the next deploy (found on an Ubuntu VM).
        self.assertIn("delete_monitor", self.host.calls)
        self.assertFalse(self.monitor_file().exists())

    def test_remove_can_be_deployed_again(self):
        self.deployed()
        app_engine.remove(self.root, "demo", self.host)
        self.host.pending = {"demo." + self.domain: "mlsk-demo-app-1"}
        app_engine.deploy(self.root, "demo", self.host)
        self.assertEqual(self.state()[0]["deployment"], "deployed")

    def test_foreign_proxy_host_is_kept(self):
        self.deployed()
        self.host.proxies["demo." + self.domain]["forward_host"] = "someone-else"
        result = app_engine.remove(self.root, "demo", self.host)
        self.assertIn("was not made by melSanKel", result["warnings"][0])
        self.assertIn("demo." + self.domain, self.host.proxies)

    def test_delete_data_needs_the_typed_name(self):
        self.deployed()
        for typed in (None, "demo", "Demo "):
            with self.assertRaisesRegex(app_engine.EngineError, "did not match"):
                app_engine.remove(self.root, "demo", self.host, delete_data=True, confirm=lambda t=typed: t)
        self.assertTrue((self.root / "demo").is_dir())
        self.assertEqual(self.state()[0]["deployment"], "deployed")

    def test_delete_data_removes_folder_volumes_monitor_and_registration(self):
        self.deployed()
        (self.root / "_lab/app-drafts/demo").mkdir(parents=True)
        result = app_engine.remove(self.root, "demo", self.host, delete_data=True, confirm=lambda: "Demo")
        self.assertTrue(result["deleted"])
        self.assertFalse((self.root / "demo").exists())
        self.assertEqual(self.state(), [])
        self.assertFalse(self.monitor_file().exists())
        self.assertFalse((self.root / "_lab/app-drafts/demo").exists())
        self.assertIn("volumes", self.host.calls)
        self.assertIn("delete_monitor", self.host.calls)
        self.assertEqual(result["warnings"], [])

    def test_a_monitor_that_cannot_be_deleted_is_a_warning_with_its_name(self):
        self.deployed()
        self.host.monitor_deleted = False
        result = app_engine.remove(self.root, "demo", self.host, delete_data=True, confirm=lambda: "Demo")
        self.assertTrue(result["deleted"])
        self.assertIn('"Demo" could not be deleted in Uptime Kuma', result["warnings"][0])
        self.assertFalse(self.monitor_file().exists())

    def test_an_error_while_deleting_the_monitor_is_a_warning_not_a_failure(self):
        self.deployed()
        self.host.fail["delete_monitor"] = RuntimeError("kuma down")
        result = app_engine.remove(self.root, "demo", self.host, delete_data=True, confirm=lambda: "Demo")
        self.assertTrue(result["deleted"])
        self.assertIn("could not be deleted in Uptime Kuma", result["warnings"][0])

    def test_delete_data_deletes_a_monitor_file_that_an_earlier_version_left(self):
        self.deployed()
        left = self.monitor_file().read_text()
        app_engine.remove(self.root, "demo", self.host)
        self.monitor_file().write_text(left)
        self.host.calls.clear()
        self.assertEqual(self.state()[0]["deployment"], "prepared")
        result = app_engine.remove(self.root, "demo", self.host, delete_data=True, confirm=lambda: "Demo")
        self.assertTrue(result["deleted"])
        self.assertIn("delete_monitor", self.host.calls)
        self.assertFalse(self.monitor_file().exists())
        self.assertEqual(result["warnings"], [])

    def test_delete_data_works_for_a_prepared_application_without_docker(self):
        self.prepare()
        app_engine.remove(self.root, "demo", self.host, delete_data=True, confirm=lambda: "Demo")
        self.assertFalse((self.root / "demo").exists())
        self.assertEqual(self.host.calls, [])

    def test_plain_remove_of_a_prepared_application_explains_the_choice(self):
        self.prepare()
        with self.assertRaises(app_engine.EngineError) as stop:
            app_engine.remove(self.root, "demo", self.host)
        self.assertEqual(stop.exception.commands, ("sudo mlsk app remove demo --delete-data",))

    def test_symbolic_link_folder_is_never_deleted(self):
        self.prepare()
        target = self.root / "elsewhere"
        target.mkdir()
        (target / "keep").write_text("x")
        import shutil
        shutil.rmtree(self.root / "demo")
        (self.root / "demo").symlink_to(target)
        with self.assertRaisesRegex(app_engine.EngineError, "is a link, so it was not deleted"):
            app_engine.remove(self.root, "demo", self.host, delete_data=True, confirm=lambda: "Demo")
        self.assertTrue((target / "keep").exists())

    def test_partly_failed_remove_keeps_the_deployed_state(self):
        self.deployed()
        self.host.fail["down"] = RuntimeError("docker is gone")
        with self.assertRaisesRegex(app_engine.EngineError, "removed only in part"):
            app_engine.remove(self.root, "demo", self.host)
        self.assertEqual(self.state()[0]["deployment"], "deployed")


if __name__ == "__main__":
    unittest.main()
