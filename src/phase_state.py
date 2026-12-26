#!/usr/bin/env python3
"""Root-owned public phase markers tied to the exact local configuration.

Only status names and a non-secret configuration digest are exposed. Secrets and
system rollback records remain in the root-only change journal.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from setup_config import load
from terminal_format import Progress, blank_line, command_block, error as _error, output, table

STATUS = Path("/var/lib/melsankel-status")
# The order and meaning of the installation steps. A new number asks every installation to run the changed steps again.
WORKFLOW_VERSION = 8
PHASE = re.compile(r"^[a-z0-9][a-z0-9-]{0,50}$")


def config_digest() -> str:
    return _configuration_digest(load())


def _configuration_digest(config):
    relevant = {section: config[section] for section in ("meta", "system", "network", "domain", "paths", "storage") if section in config}  # the notification channel is not a setting of the finished steps
    relevant['workflow_version']=WORKFLOW_VERSION
    return hashlib.sha256(json.dumps(relevant,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def stage_digest(phase,*,base=None):
    value=config_digest() if base is None else base
    if phase in ('backup-ready','first-backup'):
        # Only a change of destinations or of the local folder (the revision) asks for a new test and a first
        # backup. The time, frequency, retention and limits do not (R1, 40.2 point 5).
        try:
            revision=json.loads((Path(load()['paths']['stacks_dir'])/'_lab/backup-settings.json').read_text()).get('revision','')
        except (OSError,ValueError):
            revision=''
        value=hashlib.sha256((value+revision).encode()).hexdigest()
    return value


def suspend_timers(directory=Path('/etc/systemd/system')):
    if os.geteuid()!=0 or not os.environ.get('SUDO_USER'):
        raise PermissionError('Run timer suspension through sudo.')
    from change_journal import plan
    ownership={item['path']:item['status'] for item in plan() if item['kind']=='file'}
    for name in ('melsankel-backup','melsankel-watch'):
        path=directory/(name+'.timer')
        if not path.exists():continue
        if ownership.get(str(path))!='READY_TO_REVERT':
            raise RuntimeError('Existing timer is not verified as ours: '+str(path))
        subprocess.run(['systemctl','disable','--now',name+'.timer'],check=True,capture_output=True)


def path_for(phase: str) -> Path:
    if not PHASE.fullmatch(phase):
        raise ValueError("Invalid installation step name.")
    return STATUS / (phase + ".done")


def is_done(phase: str,*,base=None) -> bool:
    path = path_for(phase)
    if path.is_symlink() or not path.is_file():
        return phase=='telegram-connected' and _telegram_later(base)
    try:
        stored=path.read_text(encoding="ascii").strip()
        return stored==stage_digest(phase,base=base)
    except (OSError, ValueError, KeyError):
        return False


def _telegram_later(base) -> bool:
    """Telegram that was connected after an installation with ntfy only: the command writes no marker (that needs root), the saved
    connection counts. Only when the last phase of the step is done, so that a running installation still tests it."""
    if not is_done('kuma-channels',base=base):
        return False
    try:
        return json.loads((Path(load()['paths']['stacks_dir'])/'_lab/telegram.json').read_text()).get('user_id') is not None
    except (OSError,ValueError,KeyError,AttributeError):
        return False


def finished() -> list[str]:
    """Every phase that is done for the present settings. One call instead of one for every question about a phase."""
    if not STATUS.is_dir():
        return []
    base=config_digest()
    names=[path.stem for path in sorted(STATUS.glob('*.done')) if PHASE.fullmatch(path.stem)]
    return [name for name in sorted({*names,'telegram-connected'}) if is_done(name,base=base)]


# The finished phases whose result can still be seen, in the order they are looked at.
OBSERVED=('dns-core','domain-cert','core','monitoring','ntfy-started','kuma-connected','wud-started','beszel-started','extras-started','homepage-started',
          'backup-ready','first-backup','backup-timer','watch-timer')


# The exit code when the reason and the way on are already on the screen: continue.sh adds nothing then.
EXPLAINED=6


class NeedsAttention(RuntimeError):
    """Something that was finished is not in order any more. `reasons`: (what it is and what to do, commands)."""

    def __init__(self,*reasons):
        super().__init__(' '.join(text for text,_ in reasons))
        self.reasons=reasons

    def show(self):
        def commands(*lines):
            blank_line(file=sys.stderr);command_block(*lines,file=sys.stderr);blank_line(file=sys.stderr)
        for text,lines in self.reasons:
            _error(text);commands(*lines)
        output('  Then continue:',file=sys.stderr)
        commands('bash install.sh continue')


def _services_attention(root,states,slugs):
    from final_summary import service_reasons
    reasons=service_reasons(root,states,slugs)
    if reasons:raise NeedsAttention(*reasons)


def _run_visible(argv,progress):
    """A command that may ask for something or warn. Behind a progress line it runs silently first; only when it has something
    to say, the line is removed and it runs again on the terminal."""
    if progress is not None:
        silent=subprocess.run(argv,stdin=subprocess.DEVNULL,capture_output=True,text=True,start_new_session=True)
        if silent.returncode==0 and not silent.stdout.strip():return
        progress.clear()
    subprocess.run(argv,check=True)


def service_phases():
    """{phase: the services it starts}"""
    import plugins
    found={}
    for service in sorted(plugins.load('services'),key=lambda m:getattr(m,'RESTART_ORDER',100)):
        if hasattr(service,'STEP'):found.setdefault(service.STEP,[]).append(service.ID)
    return found


def finished_steps(done,channel) -> int:
    """How many of the ten steps are finished without a gap; the last one is only the summary."""
    from install_status import step_phases
    count=0
    for phases in step_phases(channel)[:-1]:
        if not set(phases)<=set(done):break
        count+=1
    return count


def verify_finished():
    """The start of a continued installation: look once at everything that is finished, on one line."""
    cfg=load();done=finished()
    count=finished_steps(done,cfg.get('notifications',{}).get('channel','ntfy'))
    phases=[phase for phase in OBSERVED if phase in done]
    if not count and not phases:return
    with Progress('Checking the finished steps') as progress:
        if phases:
            from final_summary import service_states
            groups=service_phases()
            root=Path(cfg['paths']['stacks_dir'])
            slugs=[slug for phase in phases for slug in groups.get(phase,[])]
            states=service_states(root,[{'slug':slug} for slug in slugs])
            _services_attention(root,states,slugs)
            for phase in phases:verify_live(phase,states=states,progress=progress)
        if count:
            progress.done(detail={1:'Step 1 is finished',2:'Steps 1 and 2 are finished'}.get(count,f'Steps 1 to {count} are finished'))
        else:
            progress.clear()


def verify_live(phase,*,states=None,progress=None):
    """Recheck observable completed work without replaying manual actions or generation. `states`: of the services, when they
    are known already; `progress`: the line that is shown meanwhile."""
    cfg=load();root=Path(cfg['paths']['stacks_dir'])
    services=service_phases().get(phase)
    if services:
        from final_summary import service_states
        if states is None:states=service_states(root,[{'slug':slug} for slug in services])
        _services_attention(root,states,services)
        if phase=='kuma-connected':
            _run_visible(['sudo','-H','-u',cfg['system']['username'],'mlsk','internal','autokuma-status'],progress)
    elif phase=='generate':
        import compose_files
        from app_registry import core_apps
        apps=core_apps(json.loads((root/'_lab/apps.json').read_text()))
        for app in apps:
            folder=root/app['slug']
            if not (folder/'.env').is_file():raise RuntimeError('Prepared app configuration is missing: '+app['slug'])
            subprocess.run(['docker','compose',*compose_files.arguments(folder),'--profile','*','config','--quiet'],check=True,capture_output=True)
    elif phase=='domain-cert':
        # Authentication may need current NPM credentials; its prompts must remain visible.
        _run_visible(['mlsk','cert-check','--quiet'],progress)
    elif phase=='vault-cli':
        subprocess.run(['bw','--version'],check=True,capture_output=True)
    elif phase=='backup-ready':
        import backup_manager,backup_settings
        data=backup_manager.settings()
        if backup_settings.untested(data):raise RuntimeError('The backup destinations are no longer verified. Run: mlsk backup configure')
        if backup_manager.settings().get('local'):backup_manager.local_directory()
    elif phase=='first-backup':
        import backup_manager
        names=backup_manager.selected()
        if not names:return  # no backups on purpose (10.2)
        record=json.loads((root/'_lab/backup-result.json').read_text())
        if record.get('restart_failures') or any(record.get('last_success',{}).get(n) is None for n in names):
            raise NeedsAttention(('The first full backup is not verified in every place you chose. Run it again:',['sudo mlsk backup now']))
    elif phase in ('backup-timer','watch-timer'):
        name={'backup-timer':'backup','watch-timer':'watch'}[phase]
        if phase=='backup-timer':
            import backup_manager
            if not backup_manager.selected():return
        for action in ('is-enabled','is-active'):
            subprocess.run(['systemctl',action,'--quiet','melsankel-'+name+'.timer'],check=True,capture_output=True)
def _root_owned(directory: Path) -> bool:
    return directory.stat().st_uid == 0


def mark(phase: str) -> None:
    if os.geteuid() != 0 or not os.environ.get("SUDO_USER"):
        raise PermissionError("Only the installing user, running sudo, may complete an installation step.")
    path = path_for(phase)
    if STATUS.is_symlink() or path.is_symlink():
        raise RuntimeError("Symbolic links are not allowed in the installation step markers.")
    STATUS.mkdir(mode=0o755,exist_ok=True)
    if not _root_owned(STATUS):
        raise RuntimeError("The installation step folder is not owned by root.")
    STATUS.chmod(0o755)
    fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o644)
    with os.fdopen(fd,"w",encoding="ascii") as file:
        file.write(stage_digest(phase)+"\n")
        file.flush()
        os.fsync(file.fileno())


def keep_finished(change) -> None:
    """Run `change`, which saves a setting that no finished step depends on, and keep the finished steps finished:
    the markers hold the digest of the settings, so they would all count as not done."""
    finished=[path.stem for path in sorted(STATUS.glob("*.done")) if is_done(path.stem)] if STATUS.is_dir() else []
    change()
    for phase in finished:mark(phase)


def main() -> int:
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=("check","mark","status","suspend-timers","finished","verify-finished","verify-live"))
    p.add_argument("phase",nargs="?")
    args=p.parse_args()
    try:
        if args.action=="suspend-timers":
            suspend_timers();return 0
        if args.action=='finished':
            print(*finished());return 0
        if args.action=='verify-finished':
            verify_finished();return 0
        if args.action=="status":
            phases=sorted(p.stem for p in STATUS.glob("*.done")) if STATUS.is_dir() else []
            for stage in phases:
                state = "DONE" if is_done(stage) else "STALE"
                table([(state,stage,"")])
            return 0
        if not args.phase:
            p.error("Missing installation step name.")
        if args.action=="check":
            return 0 if is_done(args.phase) else 1
        if args.action=='verify-live':
            verify_live(args.phase);return 0
        mark(args.phase)
        return 0
    except (OSError,ValueError,RuntimeError,PermissionError,KeyError,subprocess.CalledProcessError) as exc:
        if isinstance(exc,NeedsAttention):
            exc.show();return EXPLAINED
        _error(str(exc))
        return 2


if __name__=="__main__":
    sys.exit(main())

