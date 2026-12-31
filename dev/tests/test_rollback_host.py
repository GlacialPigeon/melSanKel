#!/usr/bin/env python3
"""Offline tests: no apt, systemctl, Docker or groups are modified."""
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
import rollback_host as host

events=[
 {"kind":"package_change","package":"docker-ce","previously_installed":False,"status":"planned"},
 {"kind":"package_change","package":"docker-ce","previously_installed":False,"status":"applied"},
 {"kind":"package_change","package":"curl","previously_installed":True,"status":"planned"},
 {"kind":"package_change","package":"curl","previously_installed":True,"status":"applied"},
 {"kind":"package_change","package":"tailscale","previously_installed":False,"status":"planned"},
]
assert host.managed_packages(events)==["docker-ce"]
with patch.dict(host.os.environ,{"SSH_CONNECTION":"100.101.102.103 50000 100.100.100.5 22"}):
 assert host.ssh_on_tailscale()
with patch.dict(host.os.environ,{"SSH_CONNECTION":"192.0.2.4 50000 192.0.2.20 22"}):
 assert not host.ssh_on_tailscale()
with patch.object(host,"_events",return_value=events),\
 patch.object(host,"any_other_containers",return_value=True),\
 patch.object(host,"run",side_effect=AssertionError("No package operations allowed on foreign Docker")):
 out=host.undo_host()
 assert any(x.get("packages")==["docker-ce"] and x["status"]=="MANUAL_REVIEW" for x in out)
# What purging owned Docker packages leaves behind is removed: docker0, data folders, the empty group.
import tempfile
def scenario(bridge_present=True, purge_ok=True, packages=("docker-ce",), members="", mounted=False, data_exists=True):
    calls=[]
    state={"members":members}
    package_events=[{"kind":"package_change","package":name,"previously_installed":False,"status":"applied"} for name in packages]
    if members=="gregor":
        package_events.append({"kind":"group_change","user":"gregor","group":"docker","previously_member":False,"status":"applied"})
    temp=tempfile.mkdtemp(prefix="melsankel-docker-")
    data=[str(Path(temp)/"docker"),str(Path(temp)/"containerd")]
    if data_exists:
        for name in data:
            Path(name).mkdir()
            (Path(name)/"image").write_text("x")
    def fake_run(args, timeout=240):
        calls.append(tuple(args))
        if args[:3]==["apt-get","-s","purge"]:
            return True,"\n".join("Purg "+name for name in packages)
        if args[0]=="apt-get" and "purge" in args:
            return purge_ok,""
        if args[:3]==["ip","-o","link"]:
            return bridge_present,"13: docker0: <NO-CARRIER>" if bridge_present else ""
        if args[:3]==["gpasswd","-d","gregor"]:
            state["members"]=""
        if args[:2]==["getent","group"]:
            return True,"docker:x:985:"+state["members"]
        return True,""
    with patch.object(host,"_events",return_value=package_events),\
         patch.object(host,"any_other_containers",return_value=False),\
         patch.object(host,"ssh_on_tailscale",return_value=False),\
         patch.object(host,"DOCKER_DATA",tuple(data)),\
         patch.object(host,"_mounted_inside",return_value=mounted),\
         patch.object(host,"run",side_effect=fake_run):
        return host.undo_host(),calls,data
out,calls,data=scenario()
assert ("ip","link","delete","docker0") in calls and ("groupdel","docker") in calls
assert any(x.get("link")=="docker0" and x["status"]=="REVERTED" for x in out), out
assert not any(Path(name).exists() for name in data), "Docker data folders are removed"
assert sum(1 for x in out if x.get("status")=="REMOVED" and x.get("path") in data)==2, out
out,calls,data=scenario(bridge_present=False,data_exists=False)
assert ("ip","link","delete","docker0") not in calls and not any("link" in x or x.get("path") for x in out)
out,calls,data=scenario(purge_ok=False)
assert ("ip","link","delete","docker0") not in calls and all(Path(name).exists() for name in data)
assert any(x.get("packages") and x["status"]=="MANUAL_REVIEW" for x in out)
out,calls,data=scenario(packages=("age",))
assert ("ip","link","delete","docker0") not in calls and all(Path(name).exists() for name in data), "Docker stays when it is not ours"
out,calls,data=scenario(mounted=True)
assert all(Path(name).exists() for name in data) and sum(1 for x in out if x["status"]=="PRESERVED_UNSAFE")==2, "never delete across a mount"
out,calls,data=scenario(members="someone-else")
assert ("groupdel","docker") not in calls, "a group with members stays"
# The user is removed from the group first, so the group is empty and goes in the same removal.
out,calls,data=scenario(members="gregor")
assert ("gpasswd","-d","gregor","docker") in calls and ("groupdel","docker") in calls, calls
assert calls.index(("gpasswd","-d","gregor","docker"))<calls.index(("groupdel","docker")), "group is deleted after the user left it"
assert any(x.get("group")=="docker" and x["status"]=="REMOVED" for x in out), out

# A session that is known to come through Tailscale; an unknown path (console login) is not blocked.
import contextlib
import io
import uninstall

def peer(value):
    return patch.dict(host.os.environ,{"MLSK_SSH_PEER":value,"SSH_CONNECTION":""},clear=False)
with peer("100.101.102.103"):
    assert host.session_kind()=="tailscale" and host.ssh_on_tailscale()
with peer("192.0.2.4"):
    assert host.session_kind()=="direct" and not host.ssh_on_tailscale()
with patch.dict(host.os.environ,{},clear=True),patch.object(host,"_login_session",return_value=None):
    assert host.session_kind()=="unknown" and host.ssh_on_tailscale(), "Tailscale is not ended under an unknown path"

# Without SSH_CONNECTION (sudo drops it; a console never has it) systemd-logind knows the login.
def login(text,number="7",ok=True):
    """The session as the kernel number `number` and the answer of loginctl say."""
    calls=[]
    with tempfile.NamedTemporaryFile("w") as stream:
        stream.write(number); stream.flush()
        with patch.dict(host.os.environ,{},clear=True),patch.object(host,"SESSION_ID",stream.name),\
             patch.object(host.shutil,"which",return_value="/usr/bin/loginctl"),\
             patch.object(host,"run",side_effect=lambda args: calls.append(args) or (ok,text)):
            return host.session_kind(),calls
assert login("Remote=no\nRemoteHost=\nClass=user\n")[0]=="local", "the console of the device"
assert login("Remote=no\nClass=user\n")[1][0][:3]==["loginctl","show-session","7"]
assert login("Remote=yes\nRemoteHost=192.0.2.4\nClass=user\n")[0]=="direct"
assert login("Remote=yes\nRemoteHost=100.101.102.103\nClass=user\n")[0]=="tailscale"
assert login("Remote=yes\nRemoteHost=laptop\nClass=user\n")[0]=="unknown", "a name is no proof"
assert login("Remote=no\nRemoteHost=\nClass=manager\n")[0]=="unknown", "the user manager is not a person at the device"
assert login("",ok=False)[0]=="unknown", "tmux of a login that is over"
kind,calls=login("Remote=no\nClass=user\n",number="4294967295")
assert kind=="unknown" and not calls, "no login session at all"

config={"paths":{"stacks_dir":"/opt/stacks"},"system":{"username":"gregor"},"network":{"host_ip":"192.0.2.20"}}
def run_removal(address,login_session=None,packages=("docker-ce","tailscale"),**kwargs):
    removed=[]
    out=io.StringIO()
    with peer(address),\
         patch.object(host,"_login_session",return_value=login_session),\
         patch.object(uninstall.journal,"_events",return_value=[]),\
         patch.object(uninstall,"managed_packages",return_value=list(packages)),\
         patch.object(uninstall.os,"geteuid",return_value=0),\
         patch.object(uninstall,"load",return_value=config),\
         patch.object(uninstall,"_storage_availability",return_value=(True,"")),\
         patch.object(uninstall,"remove",side_effect=lambda *a,**k: removed.append(1) or {"status":"COMPLETE","results":[]}),\
         patch.object(uninstall,"describe",return_value={"status":"PREVIEW","results":[]}),\
         patch.object(uninstall,"_preview"),patch.object(uninstall,"_summary"),\
         contextlib.redirect_stdout(out):
        code=uninstall.run_cli(**kwargs)
    return code,removed,out.getvalue()
code,removed,text=run_removal("100.101.102.103")
assert code==1 and not removed, "removal must not start in a Tailscale session"
assert "Turn Tailscale off" in text and "ssh gregor@192.0.2.20" in text and "bash install.sh uninstall" in text, text
flat=" ".join(text.split())
assert "it comes from 100.101.102.103. The removal also deletes Tailscale and would end it. Nothing was changed." in flat, text
assert "Exit in its menu can leave the connection on, this command ends it: tailscale down ssh gregor@192.0.2.20 Then run on the server: cd " in flat, text
# The commands of the installer run in its folder; below the home folder of the user it is written short.
from types import SimpleNamespace
with tempfile.TemporaryDirectory() as home:
    clone=Path(home)/"melSanKel"
    (clone/"src").mkdir(parents=True);(clone/"install.sh").touch()
    with patch.dict(host.os.environ,{"MLSK_ROOT":str(clone)}):
        with patch.object(uninstall.pwd,"getpwnam",return_value=SimpleNamespace(pw_dir=home)):
            code,removed,text=run_removal("100.101.102.103")
        assert text.count("cd ~/melSanKel\n")==2 and text.index("cd ~/melSanKel")<text.index("bash install.sh uninstall"), text
        with patch.object(uninstall.pwd,"getpwnam",side_effect=KeyError):
            assert uninstall._checkout(config)==["cd "+str(clone)]
code,removed,text=run_removal("100.101.102.103",dry_run=True)
assert code==0 and not removed, "the preview is allowed through Tailscale"
code,removed,text=run_removal("192.0.2.4")
assert code==0 and removed==[1], "a direct session may remove"
# At the device itself everything is removed; an unknown path stops before the first change, not halfway.
code,removed,text=run_removal("",login_session=("local",None))
assert code==0 and removed==[1], "a console login may remove"
code,removed,text=run_removal("")
assert code==1 and not removed and "not clear whether" in " ".join(text.split()) and "Nothing was changed" in " ".join(text.split()), text
assert "bash install.sh uninstall --over-tailscale" in text, text
code,removed,text=run_removal("",packages=("docker-ce",))
assert code==0 and removed==[1], "Tailscale was there before and stays, so the path does not matter"
code,removed,text=run_removal("",dry_run=True)
assert code==0 and not removed, "the preview is always allowed"
print("UNINSTALL SESSION OK: refused through Tailscale with the direct command, preview and direct removal allowed")
