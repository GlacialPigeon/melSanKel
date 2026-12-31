#!/usr/bin/env python3
"""Uninstall 8b: what the installation changed on the host is taken back exactly (U1-U4, U8, U13, U14, R16)."""
import io
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import change_journal as journal
import rollback_host as host


def isolated(base):
    return (patch.object(journal, "_root"), patch.object(journal, "STATE", base / "state"),
            patch.object(journal, "JOURNAL", base / "state/changes.jsonl"),
            patch.object(journal, "SNAPSHOTS", base / "state/original-configs"),
            patch.object(journal, "APT_PENDING", base / "state/apt-before.json"))


class Isolated:
    def __init__(self, base):
        self.patches = isolated(base)

    def __enter__(self):
        for item in self.patches:
            item.start()
        return self

    def __exit__(self, *exc):
        for item in reversed(self.patches):
            item.stop()


# --- the journal: apt runs (U2, R16) ---------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp, Isolated(Path(temp)):
    states = iter([
        ({"bash", "curl"}, {"bash", "curl"}),                                         # before the first run
        ({"bash", "curl", "ca-certificates", "libltdl7", "docker-ce"}, {"bash", "ca-certificates", "docker-ce"}),  # after it
        ({"bash", "curl", "ca-certificates", "libltdl7", "docker-ce"}, {"bash", "ca-certificates", "docker-ce"}),  # before the second
        ({"bash", "curl", "ca-certificates", "libltdl7", "docker-ce", "nodejs"}, {"bash", "ca-certificates", "docker-ce", "nodejs", "curl"}),
    ])
    with patch.object(journal, "_apt_snapshot", side_effect=lambda: next(states)):
        journal.apt_before()
        assert journal.APT_PENDING.is_file() and oct(journal.APT_PENDING.stat().st_mode & 0o777) == "0o600"
        journal.apt_after()
        assert not journal.APT_PENDING.exists()
        journal.apt_before()
        journal.apt_after()
    kinds = [e["kind"] for e in journal._events()]
    assert kinds == ["apt_baseline", "apt_changes", "apt_changes"], kinds
    baseline = journal._events()[0]
    assert baseline["installed"] == ["bash", "curl"], "the baseline is the state before any package was touched"
    added, marked = journal.apt_extras()
    assert added == ["ca-certificates", "docker-ce", "libltdl7", "nodejs"], added
    assert marked == ["curl"], "curl was there and automatic; the second run only marked it manual"
    # A run that never finished is still counted by the next one.
    states = iter([({"bash"}, {"bash"}), ({"bash", "x"}, {"bash"}), ({"bash", "x"}, {"bash"})])
    with patch.object(journal, "_apt_snapshot", side_effect=lambda: next(states)):
        journal.apt_before()
        journal.apt_before()
    assert journal.APT_PENDING.exists() and "x" in journal.apt_extras()[0]
    journal.apt_after()
    assert not journal.APT_PENDING.exists()
    journal.apt_after()  # nothing pending: nothing happens
    assert len([e for e in journal._events() if e["kind"] == "apt_baseline"]) == 1

# --- the journal: folders and Tailscale (U4, U8, U14) ----------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp, Isolated(Path(temp)):
    tracked = {"/root/.npm": "tree", "/etc/docker": "empty"}
    with patch.object(journal, "CREATED_DIRS", {**tracked, str(Path(temp) / "there"): "empty", str(Path(temp) / "new"): "empty"}):
        (Path(temp) / "there").mkdir()
        journal.record_created_dir(str(Path(temp) / "there"))
        journal.record_created_dir(str(Path(temp) / "new"))
        (Path(temp) / "new").mkdir()
        journal.record_created_dir(str(Path(temp) / "new"))   # the first record counts, it is not repeated
        assert journal.created_dirs() == [(str(Path(temp) / "new"), "empty")]
        assert len([e for e in journal._events() if e["kind"] == "dir_before"]) == 2
    try:
        journal.record_created_dir("/etc")
    except ValueError:
        pass
    else:
        raise AssertionError("only the tracked folders can be recorded")
    try:
        journal.record_tailscale_prefs({"AdvertiseRoutes": "not a list"})
    except ValueError:
        pass
    else:
        raise AssertionError("unexpected prefs are refused")
    journal.record_tailscale_prefs({"AdvertiseRoutes": ["10.0.0.5/32"], "CorpDNS": True, "Secret": "never kept"})
    journal.record_tailscale_prefs({"AdvertiseRoutes": [], "CorpDNS": False})
    prefs = [e for e in journal._events() if e["kind"] == "tailscale_prefs"]
    assert len(prefs) == 1 and prefs[0]["advertise_routes"] == ["10.0.0.5/32"] and prefs[0]["accept_dns"] is True
    assert "Secret" not in json.dumps(prefs) and "never kept" not in journal.JOURNAL.read_text()
    # The command line reads the prefs from standard input.
    with patch.object(sys, "stdin", io.StringIO("{}")), patch.object(sys, "argv", ["change_journal.py", "tailscale-prefs"]):
        assert journal.main() == 0

# --- the removal -----------------------------------------------------------------------------------------------------
def package(name, previous=False):
    return [{"kind": "package_change", "package": name, "previously_installed": previous, "status": "planned"},
            {"kind": "package_change", "package": name, "previously_installed": previous, "status": "applied"}]


PURGE = ("apt-get", "-o", "DPkg::Lock::Timeout=300", "-y", "purge")  # it waits when the automatic updates are busy


def undo(events, installed=None, simulate=None, allow_foreign=False, others=False, ssh_on_tailscale=False, purge_says=None):
    calls = []
    present = set(installed or ())

    def fake(args, timeout=240):
        calls.append(tuple(args))
        if purge_says and "purge" in args and "-s" not in args:
            return False, purge_says
        if args[:1] == ["dpkg-query"]:
            return (args[-1] in present), "installed" if args[-1] in present else ""
        if args[:3] == ["apt-get", "-s", "purge"]:
            wanted = list(args[3:])
            return True, "\n".join("Purg " + name for name in (simulate(wanted) if simulate else wanted))
        if args[:2] == ["getent", "group"]:
            return False, ""
        return True, ""
    with patch.object(host, "_events", return_value=events), patch.object(host, "run", side_effect=fake), \
         patch.object(host, "any_other_containers", return_value=others), \
         patch.object(host, "ssh_on_tailscale", return_value=ssh_on_tailscale), \
         patch.object(host, "remove_docker_leftovers", return_value=[]), \
         patch.object(host.shutil, "which", return_value="/usr/bin/tool"):
        return host.undo_host(allow_foreign=allow_foreign), calls


# What the apt runs pulled in goes with the packages (U2); the plan is checked first and nothing is autoremoved.
events = package("docker-ce") + package("curl", True) + [
    {"kind": "apt_changes", "added": ["docker-ce", "libltdl7", "pigz"], "newly_manual": ["curl", "gone"]}]
out, calls = undo(events, installed={"docker-ce", "libltdl7", "pigz", "curl"})
purge = [c for c in calls if c[:5] == PURGE]
assert purge == [(*PURGE, "docker-ce", "libltdl7", "pigz")], purge
assert ("apt-mark", "auto", "curl") in calls, "R16: the mark of a package that was there before goes back"
assert not any("autoremove" in " ".join(c) for c in calls)
assert calls.index(("apt-get", "-o", "DPkg::Lock::Timeout=300", "update")) < calls.index(purge[0]), "apt knows the restored sources first"
assert any(x.get("apt_mark") == ["curl"] and x["status"] == "REVERTED" for x in out), out

# If apt would remove something else for the pulled-in packages, only the packages melSanKel installed itself go.
out, calls = undo(events, installed={"docker-ce", "libltdl7", "pigz"},
                  simulate=lambda wanted: wanted + ["somebody-elses"] if "pigz" in wanted else wanted)
purge = [c for c in calls if c[:5] == PURGE]
assert purge == [(*PURGE, "docker-ce")], purge
# If even that is not enough, nothing is purged.
out, calls = undo(events, installed={"docker-ce"}, simulate=lambda wanted: wanted + ["somebody-elses"])
assert not [c for c in calls if c[:5] == PURGE]
assert any(x.get("status") == "MANUAL_REVIEW" and x.get("reason") == "Unexpected package dependencies: somebody-elses" for x in out), out
# When apt refuses, the person sees what it said.
out, calls = undo(events, installed={"docker-ce"}, purge_says="Reading\nE: Could not get lock /var/lib/dpkg/lock-frontend\n")
assert any(x.get("status") == "MANUAL_REVIEW" and x.get("reason", "").endswith("E: Could not get lock /var/lib/dpkg/lock-frontend") for x in out), out

# Foreign containers keep Docker, unless the owner agreed in the preview (U1).
out, calls = undo(events, installed={"docker-ce"}, others=True)
assert not [c for c in calls if c[:5] == PURGE] and any(x.get("status") == "MANUAL_REVIEW" for x in out)
out, calls = undo(events, installed={"docker-ce"}, others=True, allow_foreign=True)
assert [c for c in calls if c[:5] == PURGE], "agreed: Docker goes with everything in it"

# Tailscale: signed out when melSanKel installed it (U4), the two settings back when it was already there.
ours = package("tailscale") + [{"kind": "tailscale_prefs", "advertise_routes": [], "accept_dns": True}]
out, calls = undo(ours, installed={"tailscale"})
assert ("tailscale", "logout") in calls and not any(c[:2] == ("tailscale", "set") for c in calls)
first_purge = next(i for i, c in enumerate(calls) if c[:5] == PURGE)
assert calls.index(("tailscale", "logout")) < first_purge, "signed out before the package goes"
assert any(x.get("tailscale") == "logout" and x["status"] == "REVERTED" for x in out)
before = package("tailscale", True) + [{"kind": "tailscale_prefs", "advertise_routes": ["10.1.0.0/24"], "accept_dns": True}]
out, calls = undo(before)
assert ("tailscale", "set", "--accept-dns=true", "--advertise-routes=10.1.0.0/24") in calls and ("tailscale", "logout") not in calls, calls
assert any(x.get("tailscale") == "settings" and x["status"] == "REVERTED" for x in out)
unknown_prefs = package("tailscale", True) + [{"kind": "tailscale_prefs", "advertise_routes": [], "accept_dns": None}]
out, calls = undo(unknown_prefs)
assert ("tailscale", "set", "--advertise-routes=") in calls
out, calls = undo(ours, installed={"tailscale"}, ssh_on_tailscale=True)
assert ("tailscale", "logout") not in calls and any(x.get("tailscale") == "logout" and x["status"] == "MANUAL_REVIEW" for x in out)

# Folders that did not exist before (U8, U14).
with tempfile.TemporaryDirectory() as temp:
    base = Path(temp)
    cache, empty, full, kept = base / "npm", base / "empty.d", base / "full.d", base / "kept.d"
    for folder in (cache, empty, full, kept):
        folder.mkdir()
    (cache / "x").write_text("cache")
    (full / "mine").write_text("not ours")
    link = base / "link.d"
    link.symlink_to(kept)
    recorded = [{"kind": "dir_before", "path": str(path), "existed": existed}
                for path, existed in ((cache, False), (empty, False), (full, False), (kept, True), (link, False), (base / "gone", False))]
    how = {str(cache): "tree", str(empty): "empty", str(full): "empty", str(kept): "empty", str(link): "empty", str(base / "gone"): "empty"}
    with patch.object(journal, "CREATED_DIRS", how), patch.object(host, "ROOT_UID", __import__("os").getuid()):
        out = host.remove_created_dirs(recorded)
    # A cache folder that does not belong to root is not removed.
    stranger = base / "stranger"
    stranger.mkdir()
    (stranger / "theirs").write_text("x")
    with patch.object(journal, "CREATED_DIRS", {str(stranger): "tree"}), patch.object(host, "ROOT_UID", 123456):
        assert host.remove_created_dirs([{"kind": "dir_before", "path": str(stranger), "existed": False}]) == [
            {"path": str(stranger), "status": "PRESERVED_NOT_EMPTY"}]
    assert stranger.exists()
    states = {x["path"]: x["status"] for x in out}
    assert states == {str(cache): "REMOVED", str(empty): "REMOVED", str(full): "PRESERVED_NOT_EMPTY", str(link): "PRESERVED_UNSAFE"}, states
    assert not cache.exists() and not empty.exists() and (full / "mine").exists() and kept.exists() and link.is_symlink()

# mlsk selftest: the journal has what the removal needs (area Removal).
import selftest
from _sample_config import sample_config
def removal(events):
    ctx = selftest.Context(sample_config(), tempfile.mkdtemp(), journal_events=lambda: events)
    return selftest.removal_check(ctx)
assert removal(None).status == selftest.SKIPPED and "sudo mlsk selftest" in removal(None).detail
assert removal([]).status == selftest.SKIPPED
complete = [{"kind": "apt_baseline", "installed": [], "manual": []}] + package("tailscale") + package("nodejs") + [
    {"kind": "tailscale_prefs", "advertise_routes": [], "accept_dns": True},
    {"kind": "bitwarden_cli", "status": "applied"}, {"kind": "dir_before", "path": "/root/.npm", "existed": False}]
assert removal(complete).status == selftest.PASS
for drop, text in (("apt_baseline", "package state"), ("tailscale_prefs", "Tailscale settings"), ("dir_before", "npm cache")):
    result = removal([e for e in complete if e["kind"] != drop])
    assert result.status == selftest.FAIL and text in result.detail, (drop, result)
assert removal([e for e in complete if e["kind"] != "tailscale_prefs" and e.get("package") != "tailscale"]).status == selftest.PASS, \
    "Tailscale that was there before has nothing to sign out of"
assert any(area == "Removal" for area, _ in selftest.CHECKS)

# /etc/docker is deleted with the other Docker data, only because Docker is ours.
assert "/etc/docker" in host.DOCKER_DATA
print("UNINSTALL HOST OK: apt additions and manual marks restored, Tailscale signed out or settings back, created folders removed, foreign Docker needs consent")
