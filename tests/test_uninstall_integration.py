#!/usr/bin/env python3
"""Mocked integration: full removal touches only owned, checksum-sealed projects."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import uninstall
import change_journal as journal

with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)/"stacks"
    root.mkdir()
    journal_root=Path(temp)/"journal"
    app=root/"vaultwarden"
    unrelated=root/"unrelated-data"
    app.mkdir()
    unrelated.mkdir()
    compose=app/"compose.yaml"
    compose.write_text("services: {}\n")
    (app/"data").mkdir()
    (app/"data"/"db").write_text("synthetic")
    (unrelated/"keep").write_text("do not delete")
    st=app.stat()
    manifest=[
      {"kind":"managed_dir","path":str(app)},
      {"kind":"managed_dir_sealed","path":str(app),"device":st.st_dev,"inode":st.st_ino},
      {"kind":"compose_sealed","path":str(compose),
       "sha256":hashlib.sha256(compose.read_bytes()).hexdigest()},
    ]
    commands=[]
    def mocked_run(args):
        commands.append(args)
        return True,""
    with patch.object(uninstall,"STACKS_ROOT",root),\
         patch.object(journal,"STATE",journal_root),\
         patch.object(journal,"JOURNAL",journal_root/"changes.jsonl"),\
         patch.object(journal,"SNAPSHOTS",journal_root/"original-configs"),\
         patch.object(uninstall.os,"geteuid",return_value=0),\
         patch.object(uninstall,"load",return_value={"paths":{"stacks_dir":str(root)}}),\
         patch.object(uninstall,"_confirm"),\
         patch.object(uninstall,"_run",side_effect=mocked_run),\
         patch.object(uninstall,"undo_host",return_value=[]),\
         patch.object(journal,"_events",return_value=manifest),\
         patch.object(journal,"plan",return_value=[]),\
         patch.object(journal,"restore_files",return_value=[]):
        result=uninstall.remove(json_output=True)
    assert not app.exists(),result
    assert (unrelated/"keep").read_text()=="do not delete"
    assert root.exists()  # Can't remove root with unrelated data.
    assert any(cmd[0:2]==["docker","compose"] for cmd in commands)
    assert all("--remove-orphans" not in cmd for cmd in commands)
    assert all("prune" not in cmd for cmd in commands)
    recorded=json.loads((journal_root/'changes.jsonl').read_text().splitlines()[-1])
    assert recorded["kind"]=="full_uninstall"
    assert recorded["storage_disposition"]=="removed"
# An application the owner keeps: its folder stays, the removal is complete and nothing is left to review.
for stranger,expected in ((False,"COMPLETE"),(True,"INCOMPLETE_MANUAL_REVIEW")):
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)/"stacks"
        (root/"whoami").mkdir(parents=True)
        (root/"whoami"/"mark.txt").write_text("mine")
        if stranger:
            (root/"notes").mkdir()
        st=root.stat()
        listed=[{"slug":"whoami","name":"Whoami","state":"deployed"}]
        stopped=[{"app":"whoami","status":"STOPPED","detail":""}]
        with patch.object(uninstall,"STACKS_ROOT",root), \
             patch.object(uninstall.os,"geteuid",return_value=0), \
             patch.object(uninstall,"load",return_value={"paths":{"stacks_dir":str(root)}}), \
             patch.object(uninstall,"_confirm"),patch.object(uninstall,"_run",return_value=(True,"")), \
             patch.object(uninstall,"undo_host",return_value=[]), \
             patch.object(uninstall.uninstall_apps,"listing",return_value=listed), \
             patch.object(uninstall.uninstall_apps,"ask_data",return_value=set()), \
             patch.object(uninstall.uninstall_apps,"remove_all",return_value=stopped), \
             patch.object(journal,"_events",return_value=[{"kind":"root_created","path":str(root),"device":st.st_dev,"inode":st.st_ino}]), \
             patch.object(journal,"record_full_uninstall") as record, \
             patch.object(journal,"plan",return_value=[]),patch.object(journal,"restore_files",return_value=[]):
            result=uninstall.remove(json_output=True)
        assert result["status"]==expected,result
        assert (root/"whoami"/"mark.txt").read_text()=="mine"
        record.assert_called_once()
        assert not stranger or any("notes" in str(item.get("detail")) for item in result["results"]),result
print("UNINSTALL INTEGRATION OK: owned project removed, unrelated directory preserved, journal isolated to temporary state")
