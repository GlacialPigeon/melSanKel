#!/usr/bin/env python3
"""Uninstall 8a: one command, the host name as confirmation, the preview, the list of manual steps (13, 17.1, U1, U10-U12)."""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import change_journal as journal
import uninstall
import uninstall_docker


def captured(function, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = function(*args, **kwargs)
    return result, " ".join(out.getvalue().split())  # long lines are wrapped


def details(**changes):
    base = {"tracked_directories": ["/opt/stacks/pihole"], "compose_projects": ["/opt/stacks/pihole"],
            "apps": ["pihole", "vaultwarden"], "tracked_file_changes": [], "managed_network": True,
            "storage_available": True, "host_name": "raspberrypi", "backup_path": "/home/op/melSanKel_backups",
            "remote_backups": [{"name": "samba", "label": "Samba share", "location": "melSanKel_backups"}],
            "dns_stops": True,
            "docker": {"ours": True, "foreign": 0,
                       "objects": {"available": True, "foreign_containers": [], "foreign_images": 0,
                                   "foreign_volumes": 0, "our_volumes": 2}}}
    base.update(changes)
    return base


# --- --full does not exist any more; there is one removal --------------------------------------------------------
for arguments in (["--full"], ["--dry-run", "--full"]):
    with patch.object(sys, "argv", ["uninstall.py", *arguments]), contextlib.redirect_stderr(io.StringIO()) as err:
        try:
            uninstall.main()
        except SystemExit as exc:
            assert exc.code == 2 and "unrecognized arguments: --full" in err.getvalue(), err.getvalue()
        else:
            raise AssertionError("--full must be refused")
source = Path(uninstall.__file__).read_text()
assert "keep_mount_config" not in source and "full:" not in source.split("def _preview")[1].split("def _bitwarden")[0]

# --- the preview says what goes and what stays --------------------------------------------------------------------
_, text = captured(uninstall._preview, details())
for expected in ("everything it installed on this server, raspberrypi.", "Removed Services Pi-hole, Vaultwarden, with all their data Docker with all its containers, images and volumes",
                 "Stays Backups /home/op/melSanKel_backups melSanKel_backups", "Pi-hole stops. If your router"):
    assert expected in text, (expected, text)
assert text.index("Pi-hole stops") < text.index("Removed"), "what needs attention comes first"
assert "Docker also holds" not in text
# Packages by name, and only the files that really stay; no count of internal journal records.
_, text = captured(uninstall._preview, details(packages=["age", "docker-ce"], tracked_file_changes=[
    {"kind": "file", "path": "/etc/a", "status": "READY_TO_REVERT"}, {"kind": "package_change", "subject": "age", "status": "MANUAL_REVIEW"},
    {"kind": "file", "path": "/etc/hosts", "status": "PRESERVED_USER_CHANGED"}]))
assert "Packages age, docker-ce System 1 file. Added ones are deleted, changed ones get their old content back." in text and "manual review" not in text, text
assert "changed after the installation: /etc/hosts" in " ".join(text.split()) and "/etc/a" not in text, text
foreign = details(docker={"ours": True, "foreign": 4, "objects": {
    "available": True, "foreign_containers": ["web"], "foreign_images": 2, "foreign_volumes": 1, "our_volumes": 0,
    uninstall_docker.NAMES: [("container", ["web"]), ("image", ["example/one:1", "example/two:2"]), ("volume", ["f" * 64])]}})
_, text = captured(uninstall._preview, foreign)
assert ("Docker also holds 1 container, 2 images and 1 volume that belong to no service here: web, example/one:1, example/two:2, "
        "1 volume without a name. They are deleted too.") in text, text
# The names are for the text; `--json` keeps the counts as they were.
import copy
with patch.object(uninstall, "load", return_value={"paths": {"stacks_dir": "/x"}}), patch.object(uninstall, "_storage_availability", return_value=(True, "")), \
        patch.object(uninstall, "describe", return_value=copy.deepcopy(foreign)), patch.object(uninstall.os, "geteuid", return_value=0), \
        patch.object(uninstall, "session_kind", return_value="direct"), contextlib.redirect_stdout(io.StringIO()) as out:
    assert uninstall.run_cli(dry_run=True, json_output=True) == 0
assert json.loads(out.getvalue())["docker"]["objects"] == {
    "available": True, "foreign_containers": ["web"], "foreign_images": 2, "foreign_volumes": 1, "our_volumes": 0}, out.getvalue()
# Only what is there, no zeros; a single thing in the singular.
for names, expected in (([("container", []), ("image", ["example/one:1", "example/one:2"]), ("volume", [])],
                         "Docker also holds 2 images that belong to no service here: example/one:1, example/one:2. They are deleted too."),
                        ([("container", []), ("image", ["example/one:1"]), ("volume", [])],
                         "Docker also holds 1 image that belongs to no service here: example/one:1. It is deleted too."),
                        ([("container", []), ("image", []), ("volume", ["a" * 64, "b" * 64])],
                         "Docker also holds 2 volumes that belong to no service here. They are deleted too."),
                        ([("container", []), ("image", []), ("volume", ["a" * 64, "data"])],
                         "Docker also holds 2 volumes that belong to no service here: data, 1 volume without a name. They are deleted too.")):
    assert uninstall_docker.foreign_text({uninstall_docker.NAMES: names}) == expected, uninstall_docker.foreign_text({uninstall_docker.NAMES: names})
# What apt pulled in with Docker goes too, so the preview names it.
_, text = captured(uninstall._preview, details(packages=["docker-ce", "tailscale"], **{uninstall.PULLED_IN: ["iptables", "libip6tc2"]}))
assert "Packages docker-ce, iptables, libip6tc2, tailscale" in text, text
_, text = captured(uninstall._preview, details(docker={"ours": False, "foreign": 0, "objects": {"available": True}}, dns_stops=False,
                                               backup_path="", remote_backups=[]))
assert "Stays Docker it was here before melSanKel Backups there are none" in text and "Pi-hole stops" not in text, text
assert "--full" not in text

# --- confirmation: only the host name starts the removal ----------------------------------------------------------
def confirm(answers, picks=(), **changes):
    names, chosen = list(answers), list(picks)
    with patch.object(uninstall.sys.stdin, "isatty", return_value=True), contextlib.redirect_stdout(io.StringIO()):
        uninstall._confirm(details(**changes), type_name=lambda: names.pop(0), pick=lambda: chosen.pop(0))
    assert not chosen, "every question that was asked is answered"

for wrong in ("", "Raspberrypi", "yes", "raspberry"):
    try:
        confirm([wrong])
    except RuntimeError as exc:
        assert "Cancelled" in str(exc)
    else:
        raise AssertionError(f"{wrong!r} must cancel")
confirm(["raspberrypi"], ["1"])                       # the DNS question follows the name
confirm(["raspberrypi"], [], dns_stops=False)         # no Pi-hole, no DNS question
try:
    confirm(["raspberrypi"], ["2"])
except RuntimeError as exc:
    assert "Cancelled" in str(exc)
else:
    raise AssertionError("declining the DNS question cancels")
confirm(["raspberrypi"], ["1", "1"], docker=foreign["docker"])
try:
    confirm(["raspberrypi"], ["1", "2"], docker=foreign["docker"])
except RuntimeError:
    pass
else:
    raise AssertionError("declining the foreign Docker objects cancels")
confirm(["raspberrypi"], [], dns_stops=False, docker={**foreign["docker"], "ours": False})  # Docker not ours: nothing foreign is deleted
with patch.object(uninstall.sys.stdin, "isatty", return_value=False):
    try:
        uninstall._confirm(details())
    except RuntimeError as exc:
        assert "interactive terminal" in str(exc)
    else:
        raise AssertionError("no removal without a terminal")

# --- a cancelled confirmation changes nothing ----------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    commands = []
    with patch.object(uninstall.os, "geteuid", return_value=0), \
         patch.object(uninstall, "load", return_value={"paths": {"stacks_dir": str(root)}, "storage": {}}), \
         patch.object(uninstall, "_storage_availability", return_value=(True, "")), \
         patch.object(uninstall, "describe", return_value=details(tracked_directories=[])), \
         patch.object(uninstall, "_confirm", side_effect=RuntimeError("Cancelled. No changes made.")), \
         patch.object(uninstall, "_run", side_effect=lambda args: commands.append(args) or (True, "")), \
         patch.object(uninstall, "undo_host", side_effect=AssertionError("nothing may be undone")), \
         patch.object(journal, "restore_files", side_effect=AssertionError("nothing may be restored")), \
         contextlib.redirect_stdout(io.StringIO()):
        try:
            uninstall.remove()
        except RuntimeError as exc:
            assert "Cancelled" in str(exc)
        else:
            raise AssertionError("remove must stop")
    assert commands == [], commands
    # A local backup folder inside a removed folder stops the removal before the question (U9).
    inside = details(backup_path="/opt/stacks/pihole/backups")
    with patch.object(uninstall.os, "geteuid", return_value=0), \
         patch.object(uninstall, "load", return_value={"paths": {"stacks_dir": str(root)}, "storage": {}}), \
         patch.object(uninstall, "_storage_availability", return_value=(True, "")), \
         patch.object(uninstall, "describe", return_value=inside), \
         patch.object(uninstall, "_confirm", side_effect=AssertionError("asked although the backups would go")):
        try:
            uninstall.remove()
        except RuntimeError as exc:
            assert "Move the backups elsewhere first" in str(exc)
        else:
            raise AssertionError("backups inside a removed folder stop the removal")

# --- the removal order, the temporary timer, the exit code ----------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    app = root / "pihole"
    app.mkdir()
    (app / "compose.yaml").write_text("services: {}\n")
    stat = app.stat()
    import hashlib
    events = [{"kind": "managed_dir", "path": str(app)},
              {"kind": "managed_dir_sealed", "path": str(app), "device": stat.st_dev, "inode": stat.st_ino},
              {"kind": "compose_sealed", "path": str(app / "compose.yaml"),
               "sha256": hashlib.sha256((app / "compose.yaml").read_bytes()).hexdigest()}]
    commands, steps = [], []
    def run(args):
        commands.append(args)
        return True, ""
    with patch.object(uninstall, "STACKS_ROOT", root), patch.object(uninstall.os, "geteuid", return_value=0), \
         patch.object(uninstall, "load", return_value={"paths": {"stacks_dir": str(root)}, "storage": {},
                                                       "system": {"hostname": "raspberrypi", "username": "nobody"}}), \
         patch.object(uninstall, "_storage_availability", return_value=(True, "")), \
         patch.object(uninstall, "_confirm"), patch.object(uninstall, "_run", side_effect=run), \
         patch.object(uninstall, "_read", return_value=(False, "")), \
         patch.object(uninstall, "_bitwarden_logout", return_value=[]), \
         patch.object(uninstall, "undo_host", side_effect=lambda allow_foreign, step: steps.append(allow_foreign) or []), \
         patch.object(journal, "_events", return_value=events), patch.object(journal, "plan", return_value=[]), \
         patch.object(journal, "restore_files", return_value=[]), patch.object(journal, "record_full_uninstall"), \
         patch.object(uninstall.shutil, "which", return_value=None):
        result = uninstall.remove(json_output=True)
    assert result["status"] == "COMPLETE", result
    import vault_admin
    assert uninstall.VAULT_TIMERS == (vault_admin.TIMER, vault_admin.ADMIN_TIMER)
    for name in uninstall.VAULT_TIMERS:
        assert any(c[:3] == ["systemctl", "stop", name + ".timer"] for c in commands), commands
        assert any(c[:3] == ["systemctl", "reset-failed", name + ".service"] for c in commands), commands
    assert any(c[:2] == ["docker", "compose"] and "--volumes" in c for c in commands), "data always goes with the services"
    assert steps == [False], "Docker is not ours here, so foreign containers are no reason to delete anything"
    manual = [r["detail"] for r in result["results"] if r["status"] == "MANUAL_ACTION_REQUIRED"]
    assert manual and not app.exists()

# --- the manual steps come from what was recorded (U12, U10) --------------------------------------------------------
config = {"network": {"host_ip": "192.0.2.20"}, "domain": {"name": "lab.duckdns.org", "provider": "duckdns"}}
recorded = [{"kind": "tailscale_prefs", "advertise_routes": [], "accept_dns": True},
            {"kind": "group_change", "user": "op", "group": "docker", "previously_member": False, "status": "applied"}]
actions = uninstall.manual_actions(config, recorded, details())
joined = "\n".join(actions)
for expected in ("Tailscale Admin", "delete the device raspberrypi", "192.0.2.20/32", "Split DNS entry for lab.duckdns.org",
                 "Router: if its DNS server is 192.0.2.20", "DHCP reservation for 192.0.2.20",
                 "topics in the ntfy app", "clear their DNS cache", "DuckDNS", "log out and log in again"):
    assert expected in joined, (expected, joined)
assert "Check package dependencies" not in joined
# A static address that melSanKel set needed no reservation in the router, so there is none to remove.
static = "\n".join(uninstall.manual_actions({**config, "network": {"host_ip": "192.0.2.20", "stable_ip": "installer"}}, recorded, details()))
assert "Router: if its DNS server is" in static and "DHCP reservation" not in static, static
bare = "\n".join(uninstall.manual_actions({}, [], details(remote_backups=[])))
assert "Tailscale Admin" not in bare and "log out" not in bare and "Router" not in bare, bare
samba = "\n".join(uninstall.manual_actions(config, [], details(remote_backups=[
    {"name": "samba", "label": "Samba share", "location": "//nas/share/melSanKel_backups"}])))
assert "//nas/share/melSanKel_backups" in samba and "Delete them yourself" in samba

# The summary: what is gone, what stays, the steps in their order and what is only for somebody who does not come back.
# `mlsk` runs from the folder that it deletes: the names are read before (found on the Raspberry Pi, `autokuma` and `domain provider`).
with patch.object(uninstall, "clone_root", return_value=None):
    closing = uninstall._closing({**config, "network": {"host_ip": "192.0.2.20", "stable_ip": "installer"}},
                                 [*recorded, {"kind": "package_change", "package": "tailscale", "previously_installed": False, "status": "applied"}], details(), None)
closing["checkout"] = ["cd ~/melSanKel"]
whole = {"status": "COMPLETE", uninstall.CLOSING: closing, "results": [
    {"compose": "/opt/stacks/autokuma", "status": "REMOVED"}, {"path": "/etc/a", "result": "REVERTED"}, {"packages": ["tailscale", "docker-ce", "iptables"], "status": "REVERTED"},
    *({"status": "MANUAL_ACTION_REQUIRED", "detail": line} for line in actions)]}
with patch.object(uninstall.plugins, "load", return_value=[]):
    _, text = captured(uninstall._summary, whole)
assert text == ("melSanKel IS REMOVED " + text.split()[3] + " Removed Services AutoKuma, with all their data Docker with all its containers, images and volumes "
                "Packages docker-ce, iptables, tailscale System 1 file. Added ones are deleted, changed ones have their old content back. "
                "Stays Backups /home/op/melSanKel_backups melSanKel_backups STILL TO DO " + "".join(text.split("STILL TO DO ")[1].split()[0]) +
                " 1. If your router gives out 192.0.2.20 as DNS server, change that. Otherwise your whole network finds no websites. "
                "2. Restart the server, its network still has rules of Docker: sudo reboot "
                "After that it uses its network settings from before the installation. If 192.0.2.20 does not answer, look for raspberrypi in your router. "
                "3. Delete the records of the installation: cd ~/melSanKel bash install.sh reset "
                "4. Delete the device raspberrypi in Tailscale Admin: https://login.tailscale.com/admin/machines "
                "To bring everything back from a backup, after these steps: bash install.sh restore "
                "Only if you do not want melSanKel any more Tailscale delete the Split DNS entry for lab.duckdns.org "
                "DuckDNS delete the domain lab.duckdns.org in your account Phones remove the topics in the ntfy app, sign out of Tailscale "
                "Computers restart them, they remember the old names for a while Backups delete them yourself, they are never removed"), text
_, text = captured(uninstall._summary, {"status": "COMPLETE", "results": [{"app": "whoami", "status": "KEPT"}, {"app": "old", "status": "KEPT"}],
                                        uninstall.CLOSING: {**closing, "apps": {"whoami": "Whoami"}}})
assert "Applications Whoami, old, only stopped" in text, text  # the name as in the preview
_, text = captured(uninstall._summary, {**whole, uninstall.CLOSING: {**closing, "static": False}})
assert "sudo reboot 3. Delete the records" in text and "does not answer" not in text, "the router kept the address, so it stays"
# Tailscale and Docker that were here before stay: no device to delete, no restart; a reservation in the router is named.
_, text = captured(uninstall._summary, {"status": "COMPLETE", "results": [], uninstall.CLOSING: {
    **closing, "device": False, "reserved": True, "backups": False, "applications": "Your applications: Blog is still in /opt/stacks."}})
assert "Tailscale Admin" not in text and "sudo reboot" not in text and "install.sh restore" not in text and "Backups delete" not in text, text
assert "2. Log out and log in again, this session still belongs to the docker group. 3. Delete the records" in text, text
assert "Tailscale delete the route 192.0.2.20/32 and the Split DNS entry for lab.duckdns.org Router remove the DHCP reservation for 192.0.2.20" in text, text
assert "Your applications: Blog is still in /opt/stacks." in text and "Outside alarm" not in text, text
_, text = captured(uninstall._summary, {"status": "COMPLETE", "results": [], uninstall.CLOSING: {**closing, "outside": True}})
assert "Outside alarm delete the check there, or it writes to you Phones" in text, text
with tempfile.TemporaryDirectory() as folder:
    stacks = {"paths": {"stacks_dir": folder}}
    assert not uninstall._outside_alarm(stacks) and not uninstall._outside_alarm({})
    (Path(folder) / "beszel").mkdir()
    for line, on in (('HEARTBEAT_URL=""', False), ("HEARTBEAT_URL=", False), ('HEARTBEAT_URL="https://hc-ping.com/x"', True)):
        (Path(folder) / "beszel/.env").write_text('USER_EMAIL="a"\n' + line + '\nHEARTBEAT_METHOD="GET"\n')
        assert uninstall._outside_alarm(stacks) is on, line

# Exceptions are named.
results = [{"compose": "/opt/stacks/pihole", "status": "REMOVED"}, {"path": "/etc/a", "result": "REVERTED"}, {"path": "/etc/b", "result": "REVERTED"},
           {"packages": ["age"], "status": "REVERTED"}, {"app": "blog", "path": "/opt/stacks/blog", "status": "STOPPED", "detail": ""},
           ]
_, text = captured(uninstall._summary, {"status": "COMPLETE", "results": results})
assert text.startswith("melSanKel IS REMOVED") and "still there, please" not in text, text
assert "Services Pi-hole, with all their data Applications blog, only stopped, the folders are still there Packages age System 2 files. Added ones are deleted, changed ones have their old content back." in text, text
assert "STILL TO DO" in text and "bash install.sh reset" in text, text
_, text = captured(uninstall._summary, {"status": "INCOMPLETE_MANUAL_REVIEW", "results": [*results, {"path": "/x", "result": "PRESERVED_USER_CHANGED"},
                                        {"packages": ["docker-ce"], "status": "MANUAL_REVIEW", "reason": "in use"}]})
assert "This is still there, please look at it: /x it was changed after the installation Packages docker-ce: in use Removed" in text, text
_, text = captured(uninstall._summary, {"status": "INCOMPLETE", "results": [{"compose": "/opt/stacks/ntfy", "status": "FAILED", "detail": "busy"}]})
assert "THE REMOVAL STOPPED" in text and "/opt/stacks/ntfy busy" in text and text.endswith("bash install.sh uninstall") and "reset" not in text, text
# Every part of the removal has its line while it runs; `--json` writes only the report.
def part(shown):
    step = uninstall._Steps(shown, {"wud": "What's Up Docker"})
    step.title("Removing the services")
    with step(step.names["wud"]) as found:
        found.append({"status": "REMOVED"})
    with step("Packages") as found:
        found.append({"packages": ["age"], "status": "MANUAL_REVIEW"})
    return found
with contextlib.redirect_stderr(io.StringIO()) as wrong:
    found, text = captured(part, True)
assert found == [{"packages": ["age"], "status": "MANUAL_REVIEW"}] and text.startswith("Removing the services ... ") and "What's Up Docker" in text, text
assert "Packages" in wrong.getvalue() and "Packages" not in text, "a part that did not work is an error"
with contextlib.redirect_stderr(io.StringIO()) as wrong:
    assert captured(part, False)[1] == "" and not wrong.getvalue()
import re
import rollback_host
source = "".join(Path(module.__file__).read_text() for module in (uninstall, uninstall.journal, rollback_host))
for state in set(re.findall(r"""['"]((?:PRESERVED|FAILED|MANUAL_REVIEW)[A-Z_]*)['"]""", source)):
    assert state in uninstall.REASONS, state  # every state that needs a look has its reason in words
for item in ({"group": "docker"}, {"user": "op", "group": "docker"}, {"sysctl": "net.ipv4.ip_forward"}, {"npm": "@bitwarden/cli"}, {"apt_mark": ["x"]}, {"link": "docker0"},
             {"tailscale": "logout"}, {"network": "mlsk_lab"}, {"path": "/x"}, {"compose": "/y"}, {"container": "wud"}, {"packages": ["a"]}, {"app": "blog"}):
    assert uninstall._subject({**item, "status": "MANUAL_REVIEW"}) != "something", item
assert "'something'" in Path(uninstall.__file__).read_text() and set(re.findall(r'results?\.append\(\{"(\w+)"', Path(rollback_host.__file__).read_text())) <= {
    "group", "user", "sysctl", "npm", "apt_mark", "link", "tailscale", "path", "packages"}
assert "MANUAL_ACTION_REQUIRED" not in text

# --- what Docker holds ---------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    for slug, image in (("pihole", "pihole/pihole:2025.1@sha256:abc"), ("wud", "ghcr.io/getwud/wud:9.7.0")):
        (root / slug).mkdir()
        (root / slug / "compose.yaml").write_text(f"services:\n  app:\n    image: {image}\n")
    projects = [root / "pihole", root / "wud"]
    assert uninstall_docker.repository("registry:5000/team/app:1.2@sha256:ff") == "registry:5000/team/app"
    assert uninstall_docker.compose_repositories(projects) == {"pihole/pihole", "ghcr.io/getwud/wud"}
    answers = {
        "ps": "mlsk-pihole\ttrue\tmlsk-pihole\tpihole/pihole:2025.1\t/opt/stacks/pihole/data," + "e" * 64 + "\nweb\t\t\tnginx:1\nwud-self-update\t\t\tghcr.io/getwud/wud:9.7.0\t\n"
              "other-self-update\t\t\talpine\n",
        "image": "aaa\tpihole/pihole\tlatest\nbbb\tnginx\t1\nccc\t<none>\t<none>\nddd\tghcr.io/getwud/wud\naaa\tpihole/pihole\n",
        "volume": "mlsk-pihole_data\tmlsk-pihole\nanonymous\t\n" + "e" * 64 + "\t\n",  # the last one was made for the image of one of our containers
    }
    calls = []
    def docker(argv):
        calls.append(argv)
        return True, answers[argv[1]]
    counts = uninstall_docker.inventory(projects, docker)
    assert counts["available"] and counts["containers"] == 4
    assert counts["foreign_containers"] == ["web", "other-self-update"], counts
    assert counts["images"] == 4 and counts["foreign_images"] == 1, "only nginx; untagged leftovers and our repositories are ours"
    assert counts["volumes"] == 3 and counts["our_volumes"] == 2 and counts["foreign_volumes"] == 1
    assert uninstall_docker.foreign_count(counts) == 4
    assert counts[uninstall_docker.NAMES] == [("container", ["web", "other-self-update"]), ("image", ["nginx:1"]), ("volume", ["anonymous"])], counts
    assert not uninstall_docker.inventory(projects, lambda argv: (False, ""))["available"]
    # An application of the App Manager has its own lines in the preview: neither its container, image nor volume is foreign
    # (found on an Ubuntu VM: the preview called the container of the owner's own application foreign).
    (root / "web").mkdir()
    (root / "web" / "compose.yaml").write_text("services:\n  app:\n    image: nginx:1\n")
    answers["ps"] = answers["ps"].replace("web\t\t\tnginx:1", "mlsk-web-app-1\t\tmlsk-web\tnginx:1")
    answers["volume"] += "mlsk-web_data\tmlsk-web\n"
    counts = uninstall_docker.inventory(projects, docker, apps=[root / "web", root / "gone"])
    assert counts["foreign_containers"] == ["other-self-update"] and counts["foreign_images"] == 0, counts
    assert counts["our_volumes"] == 2 and counts["foreign_volumes"] == 1, counts
    # The helper WUD leaves behind goes; a container of the same name from another image stays.
    removed = []
    def helper(argv):
        if argv[:2] == ["docker", "inspect"]:
            return True, "ghcr.io/getwud/wud:9.7.0\n"
        removed.append(argv)
        return True, ""
    assert uninstall_docker.remove_helpers(projects, helper) == [{"container": "wud-self-update", "status": "REMOVED", "detail": ""}]
    assert removed == [["docker", "rm", "-f", "wud-self-update"]]
    removed.clear()
    assert uninstall_docker.remove_helpers(projects, lambda argv: (True, "alpine:3\n")) == [] and not removed
    assert uninstall_docker.remove_helpers(projects, lambda argv: (False, "")) == []

# The question already says what Enter does, so "(optional)" does not follow it.
import interaction
for optional, what, expected in ((True, "type the host name x (Enter cancels)", "  Type the host name x (Enter cancels): "),
                                 (True, "Subfolder", "  Subfolder (optional): "),
                                 (False, "Name", "  Name: ")):
    asked = []
    with patch("builtins.input", side_effect=lambda prompt: asked.append(prompt) or "x"), contextlib.redirect_stdout(io.StringIO()):
        interaction.ask(what, optional=optional)
    assert asked == [expected], asked

# describe() puts it all together
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    (root / "_lab").mkdir()
    (root / "_lab/backup-settings.json").write_text(json.dumps({"local": {"path": "/home/op/melSanKel_backups"}, "remotes": ["samba"]}))
    with patch.object(uninstall, "STACKS_ROOT", root), patch.object(journal, "_events", return_value=[
            {"kind": "package_change", "package": "docker-ce", "previously_installed": False, "status": "applied"}]), \
         patch.object(journal, "plan", return_value=[]), patch.object(uninstall.shutil, "which", return_value=None):
        found = uninstall.describe(root, True, {"system": {"hostname": "raspberrypi"}})
    assert found["host_name"] == "raspberrypi" and found["docker"]["ours"] is True
    assert found["backup_path"] == "/home/op/melSanKel_backups"
    assert found["remote_backups"][0]["name"] == "samba" and found["remote_backups"][0]["location"] == "melSanKel_backups"
    assert found["docker"]["objects"]["available"] is False and found["docker"]["foreign"] == 0

# --- without sudo `mlsk uninstall` starts itself again with sudo: that file must exist, in the clone and in the installed copy
import shutil
import subprocess
with tempfile.TemporaryDirectory() as temp:
    copy = Path(temp) / "_lab"
    shutil.copytree(Path(__file__).resolve().parents[2] / "src", copy, ignore=shutil.ignore_patterns("__pycache__"))
    fake = Path(temp) / "bin"
    fake.mkdir()
    (fake / "sudo").write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    (fake / "sudo").chmod(0o755)
    started = subprocess.run([sys.executable, "-c", "import os,sys; os.geteuid=lambda:1000; sys.path.insert(0,sys.argv[1]); import cli.base as b; b.apply_runtime=lambda:None; "
                              "sys.argv=['mlsk','uninstall','--dry-run']; import cli.main as m; m.main()", str(copy)],
                             capture_output=True, text=True, env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "SSH_CONNECTION": "192.0.2.7 1 192.0.2.1 22"})
    given = started.stdout.splitlines()
    assert given[0] == "MLSK_SSH_PEER=192.0.2.7" and given[3:] == ["uninstall", "--dry-run"], (given, started.stderr)
    assert Path(given[2]) == copy / "labctl.py" and Path(given[2]).is_file(), given
print("UNINSTALL CONFIRM OK: no --full, host name confirms, preview shows backups and foreign Docker objects, manual steps come from the journal")
