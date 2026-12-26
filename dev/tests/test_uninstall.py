#!/usr/bin/env python3
"""Uninstall ownership tests with synthetic paths; no Docker or host modification."""
import sys
import hashlib
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
import uninstall
import change_journal as journal

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    managed=root/"vaultwarden"
    user=root/"user-created"
    unsealed=root/"manual"
    for d in (managed,user,unsealed): d.mkdir()
    (managed/"compose.yaml").write_text("services: {}\n")
    (user/"compose.yaml").write_text("services: {}\n")
    st=managed.stat()
    records=[
        {"kind":"managed_dir","path":str(managed)},
        {"kind":"managed_dir_sealed","path":str(managed),"device":st.st_dev,"inode":st.st_ino},
        {"kind":"compose_sealed","path":str(managed/"compose.yaml"),"sha256":hashlib.sha256((managed/"compose.yaml").read_bytes()).hexdigest()},
        {"kind":"managed_dir","path":str(unsealed)},
    ]
    with patch.object(uninstall,"STACKS_ROOT",root), patch.object(journal,"_events",return_value=records):
        assert uninstall._owned_directories(root)==[managed]
        assert uninstall._project_list(root,uninstall._owned_directories(root))==[managed]
        details=uninstall.describe(root)
        assert str(user) not in details["tracked_directories"]
        assert str(unsealed) not in details["tracked_directories"]
        assert str(managed) in details["compose_projects"]
        (managed/"compose.yaml").write_text("services: {evil: {image: alpine}}\\n")
        try:
            uninstall._project_list(root,[managed])
        except RuntimeError:
            pass
        else:
            raise AssertionError("Modified Compose file must block destructive uninstall")
        bad=[*records[:1],{"kind":"managed_dir_sealed","path":str(managed),
                          "device":st.st_dev,"inode":st.st_ino+100}]
        with patch.object(journal,"_events",return_value=bad):
            assert uninstall._owned_directories(root)==[]
config={"paths":{"stacks_dir":"/mnt/melsankel/melSanKel"},
        "storage":{"mountpoint":"/mnt/melsankel","uuid":"disk-uuid","fstype":"ext4"}}
details={"tracked_directories":[],"compose_projects":[],"tracked_file_changes":[],
         "managed_network":False,"storage_available":False,"host_name":"test-host","backup_path":"",
         "docker":{"ours":False,"foreign":0,"objects":{"available":False}},"dns_stops":False}
with patch.object(uninstall,"os") as fake_os, \
     patch.object(uninstall,"load",return_value=config), \
     patch("host_storage.verify",side_effect=RuntimeError("selected data disk is not mounted")), \
     patch.object(uninstall,"describe",return_value=details), \
     patch.object(uninstall,"_confirm"),patch.object(uninstall,"_project_list") as projects, \
     patch.object(journal,"_events",return_value=[]),patch.object(journal,"restore_files",return_value=[]), \
     patch.object(uninstall,"undo_host",return_value=[]),patch.object(uninstall,"_run",return_value=(True,"")), \
     patch.object(uninstall,"_record_full_uninstall_if_complete",return_value=True) as record:
    fake_os.geteuid.return_value=0
    result=uninstall.remove(json_output=True)
    assert any(item.get("status")=="PRESERVED_STORAGE_UNAVAILABLE" for item in result["results"])
    projects.assert_not_called()
    record.assert_called_once()
    assert record.call_args.args[0]==config["storage"]
    assert record.call_args.args[2] is False
    assert uninstall._storage_availability(config)==(False,"selected data disk is not mounted")
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    managed=root/"vaultwarden";managed.mkdir()
    storage={"managed_fstab":True,"mountpoint":"/mnt/melsankel","uuid":"disk-uuid"}
    events=[{"kind":"managed_dir_sealed","path":str(managed)}]
    results=[{"path":"/mnt/melsankel","status":"UNMOUNTED"}]
    managed.rmdir()  # The successfully removed managed directory must be absent.
    with patch.object(journal,"_events",return_value=events), \
         patch.object(journal,"record_full_uninstall") as record:
        assert uninstall._record_full_uninstall_if_complete(storage,results)
        record.assert_called_once_with("disk-uuid","removed")
    managed.mkdir()
    with patch.object(journal,"_events",return_value=events), \
         patch.object(journal,"record_full_uninstall") as record:
        assert not uninstall._record_full_uninstall_if_complete(storage,[])
        record.assert_not_called()
    managed.rmdir()
    unavailable={"mountpoint":str(root),"uuid":"disk-uuid","managed_fstab":True}
    managed.mkdir()
    missing=[{"kind":"managed_dir","path":str(managed)}]
    with patch.object(journal,"_events",return_value=missing), \
         patch.object(journal,"record_full_uninstall") as record:
        assert uninstall._record_full_uninstall_if_complete(unavailable,[],False)
        record.assert_called_once_with("disk-uuid","unavailable")
print("UNINSTALL TEST OK: sealed ownership, unsealed/replaced dirs not adopted, untracked projects untouched, missing disk allows local cleanup and records data as unavailable")


# Bitwarden CLI data of the installing user is removed with the data; unsafe shapes are kept.
import io
import contextlib
import os
from types import SimpleNamespace
with tempfile.TemporaryDirectory() as home_dir:
    home=Path(home_dir)
    account=SimpleNamespace(pw_dir=str(home),pw_uid=os.getuid())
    config={"system":{"username":"gregor"}}
    with patch.object(uninstall.pwd,"getpwnam",return_value=account):
        assert uninstall._remove_bitwarden_data(config)==[]
        data=home/".config/melsankel-bitwarden"
        data.mkdir(parents=True)
        (data/"data.json").write_text("{}")
        assert uninstall._remove_bitwarden_data(config)==[{"path":str(data),"status":"REMOVED"}] and not data.exists()
        target=home/"elsewhere"
        target.mkdir()
        data.symlink_to(target)
        assert uninstall._remove_bitwarden_data(config)[0]["status"]=="PRESERVED_UNSAFE" and target.exists()
        data.unlink()
        data.mkdir()
        other=SimpleNamespace(pw_dir=str(home),pw_uid=os.getuid()+1)
    with patch.object(uninstall.pwd,"getpwnam",return_value=other):
        assert uninstall._remove_bitwarden_data(config)[0]["status"]=="PRESERVED_UNSAFE" and data.exists()
    with patch.object(uninstall.pwd,"getpwnam",side_effect=KeyError("gregor")):
        assert uninstall._remove_bitwarden_data(config)==[]

# After Docker was removed the summary recommends a restart (network rules stay until then).
def summary_text(results):
    out=io.StringIO()
    with contextlib.redirect_stdout(out):
        uninstall._summary({"status":"INCOMPLETE_MANUAL_REVIEW","results":results})
    return out.getvalue()
assert "Restart the server" in summary_text([{"packages":["docker-ce","tailscale"],"status":"REVERTED"}])
assert "Restart the server" not in summary_text([{"packages":["docker-ce"],"status":"MANUAL_REVIEW"}])
source=(Path(uninstall.__file__)).read_text()
assert source.index("daemon-reload")<source.index("reset-failed"), "failed unit state is cleared after the unit files are gone"
print("UNINSTALL LEFTOVERS OK: Bitwarden data removed safely, restart hint only after Docker removal, failed units cleared")
