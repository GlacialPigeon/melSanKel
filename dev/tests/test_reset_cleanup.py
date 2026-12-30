#!/usr/bin/env python3
"""Uninstall 8c: reset removes everything the installation wrote locally (U5-U7) and checks the host first (U1, U3, U6, U8, U13)."""
import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import change_journal as journal
import config_home
import reset_state as reset

uid = os.getuid()

# --- the settings folder goes as a whole, ~/.config only if the installation made it (U5) ------------------------------
with tempfile.TemporaryDirectory() as temp:
    home = Path(temp)
    folder = config_home.make_folder(home / ".config/melsankel")
    assert (folder / config_home.MARKER).is_file(), "~/.config was created with the folder"
    (folder / "config.toml").write_text("x")
    (folder / "bootstrap-packages.json").write_text("{}")      # not on the old list of four
    (folder / "something-new.json").write_text("{}")           # a file nobody listed
    (folder / "sub").mkdir()
    (folder / "sub/inside").write_text("x")
    removed = reset.remove_config_folder(folder / "config.toml", uid)
    assert removed == [folder, home / ".config"] and not (home / ".config").exists(), removed
    # ~/.config that was there before stays, and so does anything else in it.
    (home / ".config").mkdir()
    folder = config_home.make_folder(home / ".config/melsankel")
    assert not (folder / config_home.MARKER).exists()
    (folder / "config.toml").write_text("x")
    assert reset.remove_config_folder(folder / "config.toml", uid) == [folder] and (home / ".config").is_dir()
    # Created by the installation, but something else lives there now: ~/.config stays.
    (home / ".config").rmdir()
    folder = config_home.make_folder(home / ".config/melsankel")
    (home / ".config/other-program").mkdir()
    (home / ".config/rclone").mkdir()  # found on the Debian VM: rclone leaves it behind
    assert reset.remove_config_folder(folder / "config.toml", uid) == [folder] and (home / ".config/other-program").is_dir()
    assert not (home / ".config/rclone").exists()
    assert reset.remove_config_folder(folder / "config.toml", uid) == [], "nothing there: nothing to do"
    # Links and files of other users are refused, and nothing is removed.
    folder = config_home.make_folder(home / ".config/melsankel")
    target = home / "elsewhere"
    target.write_text("keep")
    (folder / "link").symlink_to(target)
    try:
        reset.remove_config_folder(folder / "config.toml", uid)
    except RuntimeError as exc:
        assert "symbolic link" in str(exc)
    else:
        raise AssertionError("a link in the folder must stop the reset")
    assert target.read_text() == "keep" and folder.is_dir()
    (folder / "link").unlink()
    (folder / "theirs").write_text("x")
    if uid == 0:
        os.chown(folder / "theirs", 4242, 4242)   # as root a file of another user can be made
    try:
        reset.remove_config_folder(folder / "config.toml", uid if uid == 0 else uid + 4242)
    except RuntimeError as exc:
        assert "another user" in str(exc)
    else:
        raise AssertionError("a file of another user must stop the reset")
    assert (folder / "theirs").exists()
    link_folder = home / "linked"
    link_folder.symlink_to(folder)
    try:
        reset.remove_config_folder(link_folder / "config.toml", uid)
    except RuntimeError as exc:
        assert "link or not a folder" in str(exc)
    else:
        raise AssertionError("a linked settings folder must stop the reset")

# --- the clone loses its logs and compiled files, the old debug log with a warning (U7) --------------------------------
with tempfile.TemporaryDirectory() as temp:
    clone = Path(temp)
    for name in ("src", "dev/tests"):
        (clone / name / "__pycache__").mkdir(parents=True)
        (clone / name / "__pycache__/x.pyc").write_text("x")
        (clone / name / f"{Path(name).name}.py").write_text("keep")
    (clone / "install-details.log").write_text("x")
    (clone / "install-events.jsonl").write_text("x")
    (clone / "install-debug.log").write_text("recovery key")
    (clone / "README.md").write_text("keep")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        removed = reset.remove_diagnostics(clone)
    names = sorted(p.name for p in removed)
    assert names == ["__pycache__", "__pycache__", "install-debug.log", "install-details.log", "install-events.jsonl"], names
    assert "install-debug.log may contain a recovery key in plain text" in out.getvalue()
    assert (clone / "README.md").exists() and (clone / "src/src.py").exists() and (clone / "dev/tests/tests.py").exists()
    assert not (clone / "src/__pycache__").exists()
    # A link is not followed.
    outside = clone / "outside"
    outside.mkdir()
    (clone / "src/__pycache__").symlink_to(outside)
    reset.remove_diagnostics(clone)
    assert outside.is_dir()

# --- reset refuses while something of the installation is still on the host (U1, U3, U6, U8, U13) ---------------------
docker = [{"kind": "package_change", "package": "docker-ce", "previously_installed": False, "status": "applied"}]

def probes(**present):
    def fake(args, **kwargs):
        if args[:3] == ["ip", "-o", "link"]:
            return SimpleNamespace(returncode=0 if present.get("bridge") else 1, stdout="", stderr="")
        if args[:2] == ["getent", "group"]:
            return SimpleNamespace(returncode=0 if present.get("group") else 2, stdout="docker:x:985:" + present.get("members", ""), stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="")
    return fake

with tempfile.TemporaryDirectory() as temp:
    base = Path(temp)
    data = [str(base / "docker"), str(base / "etc-docker")]
    home = base / "home"
    (home / ".config/melsankel-bitwarden").mkdir(parents=True)
    account = SimpleNamespace(pw_dir=str(home))
    config = {"system": {"username": "gregor"}}
    cache = str(base / "npm")
    with patch.object(reset, "DOCKER_PATHS", tuple(data)), patch.object(reset.pwd, "getpwnam", return_value=account), \
         patch.object(journal, "CREATED_DIRS", {cache: "tree"}):
        recorded = docker + [{"kind": "dir_before", "path": cache, "existed": False}]
        Path(data[0]).mkdir()
        Path(cache).mkdir()
        with patch.object(reset.subprocess, "run", side_effect=probes(bridge=True, group=True)):
            errors = reset._leftovers(recorded, config)
        for expected in (f"{data[0]} is still there (Docker data)", "The network bridge docker0 is still there, until the server restarts",
                         "The docker group is still there", f"{cache} is still there",
                         f"{home}/.config/melsankel-bitwarden is still there"):
            assert expected in errors, (expected, errors)
        assert not any(data[1] in e for e in errors), "a folder that is not there is not an error"
        # Everything gone: no errors. A docker group with members is somebody else's.
        Path(data[0]).rmdir()
        Path(cache).rmdir()
        (home / ".config/melsankel-bitwarden").rmdir()
        with patch.object(reset.subprocess, "run", side_effect=probes(group=True, members="someone")):
            assert reset._leftovers(recorded, config) == []
        # Docker that was already there is not a leftover of ours, whatever is on the disk.
        Path(data[0]).mkdir()
        with patch.object(reset.subprocess, "run", side_effect=probes(bridge=True, group=True)):
            assert reset._leftovers([{**docker[0], "previously_installed": True}], config) == []
source = Path(reset.__file__).read_text()
assert "errors.extend(_leftovers(events,config))" in source, "pending() runs the host checks"
print("RESET CLEANUP OK: settings folder removed as a whole, ~/.config only if created, logs and caches in the clone, host checks before reset")
