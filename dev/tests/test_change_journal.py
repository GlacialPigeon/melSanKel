#!/usr/bin/env python3
"""Offline revert verification. Never edits host files or invokes sudo/docker."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
import change_journal as j

with tempfile.TemporaryDirectory() as tmp, patch.object(j,"_root"):
    base=Path(tmp)
    j.STATE=base/"state"
    j.JOURNAL=j.STATE/"changes.jsonl"
    j.SNAPSHOTS=j.STATE/"original-configs"
    existing=base/"existing.conf"
    existing.write_text("before\n")
    created=base/"created.conf"
    j.before_file(str(existing))
    j.before_file(str(created))
    existing.write_text("after\n")
    created.write_text("new\n")
    j.after_file(str(existing))
    j.after_file(str(created))
    before=j.plan()
    assert len([x for x in before if x["status"]=="READY_TO_REVERT"])==2
    created.write_text("user modified\n")
    result=j.restore_files()
    assert existing.read_text()=="before\n"
    assert created.read_text()=="user modified\n"
    assert any(x["result"]=="PRESERVED_USER_CHANGED" for x in result)
    assert any(x["result"]=="REVERTED" for x in result)

with tempfile.TemporaryDirectory() as tmp, patch.object(j,"_root"):
    base=Path(tmp)
    j.STATE=base/"state"
    j.JOURNAL=j.STATE/"changes.jsonl"
    j.SNAPSHOTS=j.STATE/"original-configs"
    created=base/"new-file"
    j.before_file(str(created))
    created.write_text("generated")
    j.after_file(str(created))
    assert j.restore_files()[0]["result"]=="REVERTED"
    assert not created.exists()
    unsealed=base/"unsealed-file"
    j.before_file(str(unsealed))
    unsealed.write_text("partial")
    assert j.restore_files()[0]["result"]=="PRESERVED_NOT_SEALED"
    assert unsealed.exists()
    retained=base/"fstab"
    retained.write_text("managed mount\n")
    j.before_file(str(retained))
    retained.write_text("active mount\n")
    j.after_file(str(retained))
    assert j.restore_files(skip_paths=(str(retained),))[0]["result"]=="PRESERVED_BY_DESIGN"
    assert retained.read_text()=="active mount\n"
with tempfile.TemporaryDirectory() as tmp, patch.object(j,"_root"):
    base=Path(tmp)
    j.STATE=base/"state"
    j.JOURNAL=j.STATE/"changes.jsonl"
    j.SNAPSHOTS=j.STATE/"original-configs"
    with patch.object(j,"MANAGED_ROOT",base):
        project=base/"test-app"
        j.create_managed_dir(str(project))
        assert project.is_dir()
        j.create_managed_dir(str(project))  # Idempotent and sealed.
        outside=base/"existing-user-data"
        outside.mkdir()
        try:
            j.create_managed_dir(str(outside))
        except RuntimeError:
            pass
        else:
            raise AssertionError("Never adopt existing user data")
        unsealed=base/"interrupted"
        j.record_managed_dir(str(unsealed))
        unsealed.mkdir()
        try:
            j.create_managed_dir(str(unsealed))
        except RuntimeError:
            pass
        else:
            raise AssertionError("Never adopt a directory created after an unsealed intent")
with tempfile.TemporaryDirectory() as tmp, patch.object(j,"_root"):
    base=Path(tmp)
    j.STATE=base/"state"
    j.JOURNAL=j.STATE/"changes.jsonl"
    j.SNAPSHOTS=j.STATE/"original-configs"
    root=base/"stacks"
    with patch.object(j,"MANAGED_ROOT",root):
        j.create_stacks_root()
        assert root.is_dir()
        assert len([e for e in j._events() if e.get("kind")=="root_created"])==1
        j.create_stacks_root()
        assert len([e for e in j._events() if e.get("kind")=="root_created"])==1
        root.rmdir()
        assert not root.exists()

with tempfile.TemporaryDirectory() as tmp, patch.object(j,"_root"):
    base=Path(tmp)
    j.STATE=base/"state"
    j.JOURNAL=j.STATE/"changes.jsonl"
    j.SNAPSHOTS=j.STATE/"original-configs"
    root=base/"stacks"
    root.mkdir(mode=0o700)
    initial=root.stat().st_mode
    with patch.object(j,"MANAGED_ROOT",root):
        j.create_stacks_root()
        assert root.stat().st_mode==initial
        assert not any(e.get("kind")=="root_created" for e in j._events())
with tempfile.TemporaryDirectory() as tmp, patch.object(j, "_root"):
    base = Path(tmp)
    j.STATE = base / "state"
    j.JOURNAL = j.STATE / "changes.jsonl"
    j.SNAPSHOTS = j.STATE / "original-configs"
    for action in ("bw-cli", "bw-cli-applied"):
        with patch.object(sys, "argv", ["change_journal.py", action]):
            assert j.main() == 0
    assert [(event["kind"], event["status"]) for event in j._events()] == [
        ("bitwarden_cli", "planned"), ("bitwarden_cli", "applied")
    ]

print("JOURNAL TEST OK: root-only snapshots, sealed changes, safe rollback, preserve external edits")


# A package or group change is written as planned and as applied; the plan lists it once.
with tempfile.TemporaryDirectory() as tmp, patch.object(j,"_root"):
    j.STATE=Path(tmp)/"state"
    j.JOURNAL=j.STATE/"changes.jsonl"
    j.SNAPSHOTS=j.STATE/"original-configs"
    j.record_package("curl",False)
    j.record_package("curl",False,"applied")
    j.record_package("age",False)
    j.record_package("age",False,"applied")
    j.record_group("gregor","docker",False)
    j.record_group("gregor","docker",False,"applied")
    j.record_forwarding("0","planned")
    j.record_forwarding("0","applied")
    j.record_kernel_options("/boot/firmware/cmdline.txt",["cgroup_memory=1"],"planned")
    j.record_kernel_options("/boot/firmware/cmdline.txt",["cgroup_memory=1"],"applied")
    review=[x for x in j.plan() if x["status"]=="MANUAL_REVIEW"]
    assert sorted((x["kind"],x["subject"]) for x in review)==[("group_change","gregor"),("ip_forward",None),("kernel_options","/boot/firmware/cmdline.txt"),("package_change","age"),("package_change","curl")], review
print("JOURNAL PLAN OK: one item per package, group and setting")
