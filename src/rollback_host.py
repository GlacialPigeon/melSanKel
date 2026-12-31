#!/usr/bin/env python3
"""Conservative cleanup of verified melSanKel system changes."""
import ipaddress
import contextlib
import os
import re
import shutil
import subprocess
import raspberry_pi
import packages as package_system
from change_journal import _events, apt_extras, created_dirs


def run(args,timeout=240):
    try:
        p=subprocess.run(args,text=True,capture_output=True,timeout=timeout,check=False)
        return p.returncode == 0, p.stdout if p.returncode == 0 else p.stderr[-600:]
    except (OSError,subprocess.TimeoutExpired) as exc:
        return False,type(exc).__name__


ROOT_UID=0
DOCKER_DATA=("/var/lib/docker","/var/lib/containerd","/etc/docker")


def _mounted_inside(path):
    """True when `path` or anything below it is a mount point (never delete across a mount)."""
    try:
        mounts=[line.split()[1] for line in open("/proc/mounts") if line.strip()]
    except (OSError,IndexError):
        return True
    return any(m==path or m.startswith(path.rstrip("/")+"/") for m in mounts)


def remove_docker_leftovers():
    """What purging the Docker packages leaves behind: the docker0 bridge and the data and configuration folders.

    Only called after melSanKel purged Docker packages it had installed itself and no other container exists.
    """
    results=[]
    present,_=run(["ip","-o","link","show","dev","docker0"])
    if present:
        ok,_=run(["ip","link","delete","docker0"])
        results.append({"link":"docker0","status":"REVERTED" if ok else "MANUAL_REVIEW"})
    for name in DOCKER_DATA:
        if not os.path.lexists(name):
            continue
        if os.path.islink(name) or not os.path.isdir(name) or _mounted_inside(name):
            results.append({"path":name,"status":"PRESERVED_UNSAFE"})
            continue
        try:
            shutil.rmtree(name)
            results.append({"path":name,"status":"REMOVED"})
        except OSError:
            results.append({"path":name,"status":"MANUAL_REVIEW"})
    return results


def remove_empty_docker_group():
    """The group the Docker package created is removed once nobody belongs to it (after the user was removed)."""
    found,line=run(["getent","group","docker"])
    if found and line.strip().split(":")[-1]=="":
        ok,_=run(["groupdel","docker"])
        return [{"group":"docker","status":"REMOVED" if ok else "MANUAL_REVIEW"}]
    return []


def managed_packages(events):
    first={}
    applied=set()
    for event in events:
        if event.get("kind")!="package_change":
            continue
        name=event["package"]
        first.setdefault(name,event.get("previously_installed",True))
        if event.get("status")=="applied":
            applied.add(name)
    return sorted(name for name in applied if first[name] is False)


def _address(text):
    try:
        return ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return None


def _peer_address():
    peer=(os.environ.get("MLSK_SSH_PEER") or os.environ.get("SSH_CONNECTION","")).split()
    return _address(peer[0]) if peer else None


SESSION_ID="/proc/self/sessionid"


def _login_session():
    """What systemd-logind knows about the login this command belongs to: ("local", None), ("remote", address or None)
    or None. The session number of the kernel survives sudo, which drops SSH_CONNECTION. Only a session of a person
    counts: the user manager (`Class=manager`) also says "not remote", whoever is behind it."""
    try:
        with open(SESSION_ID) as stream:
            number=stream.read().strip()
    except OSError:
        return None
    if not number.isdigit() or number=="4294967295" or not shutil.which("loginctl"):
        return None
    ok,out=run(["loginctl","show-session",number,"--property=Remote","--property=RemoteHost","--property=Class"])
    if not ok:
        return None
    values=dict(line.split("=",1) for line in out.splitlines() if "=" in line)
    if not values.get("Class","").startswith("user"):
        return None
    if values.get("Remote")=="yes":
        return "remote",_address(values.get("RemoteHost",""))
    return ("local",None) if values.get("Remote")=="no" else None


def _is_tailscale_address(addr):
    return addr in ipaddress.ip_network("100.64.0.0/10") or addr in ipaddress.ip_network("fd7a:115c:a1e0::/48")


OVER_TAILSCALE='MLSK_OVER_TAILSCALE'  # set by `uninstall --over-tailscale`: the owner accepts that the connection ends


def session_address():
    """Where this session comes from, for the text that says why the removal does not start."""
    login=None if _peer_address() else _login_session()
    return str(_peer_address() or (login[1] if login else None) or 'an unknown address')


def session_kind():
    """How the person reaches this device: 'tailscale', 'direct' (SSH in the local network), 'local' (at the device or
    in the console of the virtual machine) or 'unknown'."""
    if os.environ.get(OVER_TAILSCALE)=='1':
        return 'direct'
    addr=_peer_address()
    if addr is None:
        login=_login_session()
        if login and login[0]=="local":
            return 'local'
        addr=login[1] if login else None
    if addr is None:
        return 'unknown'
    return 'tailscale' if _is_tailscale_address(addr) else 'direct'


def ssh_on_tailscale():
    """True also for an unknown access path: Tailscale is never ended under a session that may need it."""
    return session_kind() in ('tailscale','unknown')


def any_other_containers():
    if not shutil.which("docker"):
        return False
    success,out=run(["docker","ps","-a","--format","{{.ID}}"])
    return not success or bool(out.strip())


def purge_candidates(events):
    """(packages melSanKel installed itself, packages apt pulled in with them, packages apt only marked manual)."""
    ours=managed_packages(events)
    added,marked=apt_extras(events)
    return ours,[name for name in added if name not in ours],marked


def _installed(names):
    found=[]
    for name in names:
        ok,out=run(package_system.state(name))
        if ok and out.strip()=="installed":
            found.append(name)
    return found


def pulled_in(events):
    """The packages apt added together with ours, as far as they are still here: they go in the same removal (U2)."""
    ours,extras,_=purge_candidates(events)
    return _installed(extras) if ours and extras else []


def undo_tailscale(events):
    """Tailscale (U4): a package melSanKel installed is signed out before it is purged; otherwise the two settings go back."""
    results=[]
    prefs=next((e for e in events if e.get("kind")=="tailscale_prefs"),None)
    if not shutil.which("tailscale"):
        return results
    if "tailscale" in managed_packages(events):
        if ssh_on_tailscale():
            return [{"tailscale":"logout","status":"MANUAL_REVIEW","reason":"This session may run through Tailscale"}]
        ok,_=run(["tailscale","logout"])
        return [{"tailscale":"logout","status":"REVERTED" if ok else "MANUAL_REVIEW"}]
    if prefs:
        command=["tailscale","set"]
        if prefs.get("accept_dns") is not None:
            command.append("--accept-dns="+("true" if prefs["accept_dns"] else "false"))
        command.append("--advertise-routes="+",".join(prefs.get("advertise_routes",[])))
        ok,_=run(command)
        results.append({"tailscale":"settings","status":"REVERTED" if ok else "MANUAL_REVIEW"})
    return results


def remove_created_dirs(events):
    """Folders that did not exist before the installation (U8, U14): caches with their content, the others only if empty."""
    results=[]
    for path,how in created_dirs(events):
        if not os.path.lexists(path):
            continue
        if os.path.islink(path) or not os.path.isdir(path):
            results.append({"path":path,"status":"PRESERVED_UNSAFE"})
        elif how=="tree" and os.stat(path).st_uid==ROOT_UID:
            try:
                shutil.rmtree(path)
                results.append({"path":path,"status":"REMOVED"})
            except OSError:
                results.append({"path":path,"status":"MANUAL_REVIEW"})
        else:
            try:
                os.rmdir(path)
                results.append({"path":path,"status":"REMOVED"})
            except OSError:
                results.append({"path":path,"status":"PRESERVED_NOT_EMPTY"})
    return results


@contextlib.contextmanager
def _silent(label):
    yield []


def undo_host(allow_foreign=False,step=_silent):
    """Return structured results and leave unprovable changes untouched.

    `allow_foreign`: the owner confirmed in the preview that containers, images and volumes melSanKel did not
    create are deleted together with Docker (U1). Without it they keep Docker and the docker group in place.
    `step`: shows one line for each long part, see uninstall._Steps.
    """
    events=_events()
    results=[]
    forwarding=[x for x in events if x.get("kind")=="ip_forward"]
    if forwarding and any(x.get("status")=="applied" for x in forwarding):
        old=forwarding[0]["original"]
        good,current=run(["sysctl","-n","net.ipv4.ip_forward"])
        if good and current.strip()=="1" and old in ("0","1"):
            ok,details=run(["sysctl","-w","net.ipv4.ip_forward="+old])
            results.append({"sysctl":"net.ipv4.ip_forward","status":"REVERTED" if ok else "MANUAL_REVIEW"})
        else:
            results.append({"sysctl":"net.ipv4.ip_forward","status":"PRESERVED_CHANGED"})
    results.extend(raspberry_pi.undo(events))
    if shutil.which("tailscale") and ("tailscale" in managed_packages(events) or any(e.get("kind")=="tailscale_prefs" for e in events)):
        with step('Tailscale') as found:
            found.extend(undo_tailscale(events))
        results.extend(found)
    foreign=any_other_containers() and not allow_foreign
    bitwarden=any(e.get("kind")=="bitwarden_cli" and e.get("status")=="applied" for e in events)
    with (step if bitwarden or managed_packages(events) else _silent)('Packages') as found:
        found.extend(_undo_packages(events,foreign,bitwarden))
    results.extend(found)
    groups=[e for e in events if e.get("kind")=="group_change" and
            e.get("group")=="docker" and e.get("status")=="applied" and
            not e.get("previously_member")]
    for user in sorted(set(x["user"] for x in groups)):
        if foreign or not re.fullmatch(r"[a-z_][a-z0-9_-]*",user):
            results.append({"user":user,"group":"docker","status":"MANUAL_REVIEW"})
            continue
        ok,_=run(["gpasswd","-d",user,"docker"])
        results.append({"user":user,"group":"docker","status":"REVERTED" if ok else "MANUAL_REVIEW"})
    if any(item.get("status")=="REVERTED" and "docker-ce" in item.get("packages",[]) for item in found):
        results.extend(remove_empty_docker_group())
    results.extend(remove_created_dirs(events))
    return results


def _undo_packages(events,foreign,bitwarden):
    """The Bitwarden CLI, the packages of the installation and what purging Docker leaves behind."""
    results=[]
    if bitwarden:
        if shutil.which("npm"):
            ok,_=run(["npm","uninstall","--global","@bitwarden/cli"])
            results.append({"npm":"@bitwarden/cli","status":"REVERTED" if ok else "MANUAL_REVIEW"})
        else:
            results.append({"npm":"@bitwarden/cli","status":"MANUAL_REVIEW"})
    packages,extras,marked=purge_candidates(events)
    if packages:
        if foreign or ("tailscale" in packages and ssh_on_tailscale()):
            results.append({"packages":packages,"status":"MANUAL_REVIEW",
                            "reason":"Docker data in use or SSH through Tailscale"})
        else:
            # The repositories are back as they were; apt must know that before it plans anything.
            run(package_system.UPDATE,900)
            # The packages melSanKel installed and, apart from them, exactly what its apt runs pulled in (U2).
            # apt plans first: it may remove nothing else. No autoremove.
            for wanted in (packages+_installed(extras),packages):
                ok,preview=run(package_system.purge_plan(*wanted))
                removes=package_system.removed_by_plan(preview)
                if ok and removes.issubset(set(wanted)):
                    done,said=run(package_system.purge(*wanted),900)  # another package program may be busy
                    results.append({"packages":wanted,"status":"REVERTED"} if done else
                                   {"packages":wanted,"status":"MANUAL_REVIEW","reason":"the package system said: "+(said.strip().splitlines() or ["nothing"])[-1],
                                    "command":package_system.purge_by_hand(*wanted)})
                    if done and "docker-ce" in packages:
                        results.extend(remove_docker_leftovers())
                    if done:
                        # Packages that were there before and only got the "manual" mark back to "automatic" (R16).
                        again=_installed(marked)
                        if again:
                            fixed,_=run(package_system.mark_automatic(*again))
                            results.append({"apt_mark":again,"status":"REVERTED" if fixed else "MANUAL_REVIEW"})
                    break
            else:
                results.append({"packages":packages,"status":"MANUAL_REVIEW",
                                "reason":"Unexpected package dependencies"+(": "+", ".join(sorted(removes-set(packages))) if ok else "")})
    return results
