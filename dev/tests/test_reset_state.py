#!/usr/bin/env python3
"""Offline safety checks for reset eligibility; never resets actual host state."""
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
import reset_state as reset
import change_journal as journal

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    old=root/"previous.conf"
    old.write_text("original\n")
    new=root/"managed.conf"
    previous=hashlib.sha256(old.read_bytes()).hexdigest()
    records=[{"kind":"file_before","path":str(old),"existed":True,"sha256":previous},
             {"kind":"file_before","path":str(new),"existed":False}]
    with patch.object(journal,"_events",return_value=records),patch.object(reset,"load",return_value={}):
        assert reset.pending()==[]
        new.write_text("not yet removed")
        assert any("is still there" in entry for entry in reset.pending())
        new.unlink()
        old.write_text("user edited")
        assert any("is not as it was" in entry for entry in reset.pending())
    config={"storage":{"managed_fstab":True,"mountpoint":"/mnt/melsankel","uuid":"disk-uuid"}}
    with patch.object(journal,"_events",return_value=[]),patch.object(reset,"load",return_value=config), \
         patch("host_storage.mount_info",return_value={}),patch("host_storage.verify") as verify, \
         patch.object(reset.Path,"read_text",return_value="# restored fstab\n"):
        assert any("The data disk could not be checked" in error for error in reset.pending())
        verify.assert_not_called()
    proof=[{"kind":"full_uninstall","status":"applied","storage_uuid":"disk-uuid",
         "storage_disposition":"removed"}]
    with patch.object(journal,"_events",return_value=proof),patch.object(reset,"load",return_value=config), \
         patch("host_storage.mount_info",return_value={}),patch("host_storage.verify") as verify, \
         patch.object(reset.Path,"read_text",return_value="# restored fstab\n"):
        assert reset.pending()==[]  # Full uninstall recorded data removal before unmounting.
        verify.assert_not_called()
    with patch.object(journal,"_events",return_value=[]),patch.object(reset,"load",return_value=config), \
         patch("host_storage.mount_info",return_value={}),patch("host_storage.verify") as verify, \
         patch.object(reset.Path,"read_text",return_value="UUID=disk-uuid /mnt/melsankel ext4 defaults 0 2\n"):
        assert reset.pending()==[]
        verify.assert_called_once_with(config)  # Existing mount configuration must still verify.
    with patch.object(journal,"_events",return_value=[]),patch.object(reset,"load",return_value=config), \
         patch("host_storage.mount_info",return_value={"target":"/mnt/melsankel"}), \
         patch("host_storage.verify",side_effect=RuntimeError("wrong disk mounted")), \
         patch.object(reset.Path,"read_text",return_value="# restored fstab\n"):
        assert any("could not be checked" in error for error in reset.pending())
    unavailable=[{"kind":"full_uninstall","status":"applied","storage_uuid":"disk-uuid",
                  "storage_disposition":"unavailable"}]
    with patch.object(journal,"_events",return_value=unavailable),patch.object(reset,"load",return_value=config), \
         patch("host_storage.mount_info",return_value={"target":"/mnt/melsankel"}), \
         patch("host_storage.verify",side_effect=RuntimeError("selected disk unavailable")), \
         patch.object(reset.Path,"read_text",return_value="# restored fstab\\n"):
        assert reset.pending()==[]  # Explicit unavailable disposition permits local reset.

config_without_managed_fstab={"storage":{"managed_fstab":False,
                                       "mountpoint":"/mnt/melsankel","uuid":"disk-uuid"}}
unavailable_proof=[{"kind":"full_uninstall","status":"applied","storage_uuid":"disk-uuid",
                    "storage_disposition":"unavailable"}]
with patch.object(journal,"_events",return_value=unavailable_proof), \
     patch.object(reset,"load",return_value=config_without_managed_fstab), \
     patch("host_storage.verify",side_effect=RuntimeError("selected disk unavailable")):
    assert reset.pending()==[]  # This also works when the installer did not manage fstab.

# The applications the owner chose to keep stay in the data folder; that must not block a new start.
with tempfile.TemporaryDirectory() as tmp:
    stacks=Path(tmp)/"stacks"
    stacks.mkdir()
    core=stacks/"pihole"
    records=[{"kind":"root_created","path":str(stacks)},{"kind":"managed_dir","path":str(core)},
             {"kind":"managed_dir_sealed","path":str(core)}]
    with patch.object(journal,"_events",return_value=records),patch.object(reset,"load",return_value={}):
        assert reset.pending()==[f"{stacks} is still there"]  # empty: ours, should be gone
        (stacks/"whoami").mkdir()
        assert reset.pending()==[],reset.pending()
        core.mkdir()
        errors=reset.pending()
        assert errors==[f"{stacks} is still there",f"{core} is still there"],errors

# IPv4 forwarding: the value before melSanKel's change may have been Docker's own; removing Docker turns it off.
from types import SimpleNamespace
def forwarding_errors(original,current,file_exists=False):
    records=[{"kind":"ip_forward","original":original,"status":"planned"},
             {"kind":"ip_forward","original":original,"status":"applied"}]
    class Routing:
        def exists(self):return file_exists
    with patch.object(journal,"_events",return_value=records),patch.object(reset,"load",return_value={}),\
         patch.object(reset,"ROUTING_FILE",Routing()),\
         patch.object(reset.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=current+"\n")):
        return [e for e in reset.pending() if "forwarding" in e]
assert forwarding_errors("1","0")==[], "Docker's forwarding is gone with Docker (restart)"
assert forwarding_errors("1","1")==[] and forwarding_errors("0","0")==[]
assert forwarding_errors("0","1"), "left on although it was off before"
assert forwarding_errors("1","0",file_exists=True), "our setting file must be gone"
print("RESET OK: forwarding check accepts Docker's own value, refuses a forced one")

with tempfile.TemporaryDirectory() as tmp:
    config=Path(tmp)/"config.toml"
    state=Path(tmp)/"storage-reboot.json"
    state.write_text('{"verified":true}\\n')
    reset._clear_setup_state(config,os.getuid())
    assert not state.exists()
    target=Path(tmp)/"target.json";target.write_text("keep\\n")
    state.symlink_to(target)
    try:reset._clear_setup_state(config,os.getuid())
    except RuntimeError as exc:assert "symbolic link" in str(exc)
    else:raise AssertionError("Reset must not follow or remove an unexpected state symlink.")
    assert target.read_text()=="keep\\n" and state.is_symlink()

with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);config=root/'config.toml';archive=root/'original-backup.age';archive.write_text('preserve')
    states=['storage-reboot.json','disk-preparation.json','restore-location.json','setup-progress.json']
    for name in states:(root/name).write_text('{}')
    real_stat=Path.stat
    def state_stat(path,*args,**kwargs):
        info=real_stat(path,*args,**kwargs)
        if path.name=='disk-preparation.json':
            values=list(info);values[4]=0;return os.stat_result(values)
        return info
    (root/'restore-location.json').unlink();(root/'restore-location.json').symlink_to(archive)
    with patch.object(Path,'stat',state_stat):
        try:reset._clear_setup_state(config,os.getuid())
        except RuntimeError:pass
        else:raise AssertionError('Unexpected setup state link accepted')
        assert all((root/name).exists() for name in states),'Reset partially cleared checkpoints before validating all of them'
        (root/'restore-location.json').unlink();(root/'restore-location.json').write_text('{}')
        reset._clear_setup_state(config,os.getuid())
    assert not any((root/name).exists() for name in states) and archive.read_text()=='preserve'
# The end names both ways on: a new installation and the backup.
import contextlib,io,pwd
import restore_install
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);(root/'state').mkdir();out=io.StringIO()
    with patch.object(reset.os,'geteuid',return_value=0),patch.dict(os.environ,{'SUDO_USER':pwd.getpwuid(os.getuid()).pw_name}), \
         patch.object(journal,'STATE',root/'state'),patch.object(reset,'pending',return_value=[]),patch.object(reset.sys.stdin,'isatty',return_value=True), \
         patch.object(reset,'choose_number',return_value='1'),patch.object(reset,'config_path',return_value=root/'settings/config.toml'), \
         patch.object(reset,'STATUS',root/'status'),patch.object(restore_install,'discard'),patch.object(reset,'remove_diagnostics'),contextlib.redirect_stdout(out):
        assert reset.main()==0
    assert not (root/'state').exists()
    assert out.getvalue().split('are deleted.')[1]=="""

  Start a new installation:

    bash install.sh

  Or bring everything back from a backup:

    bash install.sh restore
""",out.getvalue()
print("RESET TEST OK: verify mounts; honor unavailable-disk uninstall proof; clear stale state safely; refuse symlinks")

