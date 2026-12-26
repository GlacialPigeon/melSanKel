"""Place newly installed Docker and containerd stores on the selected disk."""
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from terminal_format import error as _error, status as _status
import change_journal as journal
from setup_config import load
from host_storage import verify
from system_command import quiet


def configure():
    cfg=load();verify(cfg)
    if not cfg.get('storage'):return
    events=journal._events()
    ownership={}
    for event in events:
        if event.get('kind')=='package_change':ownership.setdefault(event['package'],event.get('previously_installed',True))
    if ownership.get('docker-ce',True):
        print('  Existing Docker storage is preserved.')
        return
    if ownership.get('containerd.io',True):
        raise RuntimeError('Existing containerd storage requires manual review before using an external disk.')
    root=Path(cfg['paths']['stacks_dir'])
    journal.create_stacks_root()
    for name in ('_docker','_containerd'):journal.create_managed_dir(str(root/name))
    # The install has not started application containers yet.
    listed=subprocess.run(['docker','ps','-aq'],capture_output=True,text=True,check=True)
    if listed.stdout.strip():raise RuntimeError('Storage configuration requires an empty new Docker installation.')
    daemon=Path('/etc/docker/daemon.json');journal.record_created_dir(str(daemon.parent));daemon.parent.mkdir(mode=0o755,exist_ok=True)
    values=json.loads(daemon.read_text()) if daemon.exists() else {}
    if values.get('data-root','/var/lib/docker') not in ('/var/lib/docker',str(root/'_docker')):
        raise RuntimeError('Existing custom Docker data-root was preserved; review it manually.')
    containerd=Path('/etc/containerd/config.toml');journal.record_created_dir(str(containerd.parent));containerd.parent.mkdir(mode=0o755,exist_ok=True)
    text=containerd.read_text() if containerd.exists() else 'version = 2\n'
    current=tomllib.loads(text).get('root','/var/lib/containerd')
    if current not in ('/var/lib/containerd',str(root/'_containerd')):
        raise RuntimeError('Existing custom containerd root was preserved; review it manually.')
    quiet(['systemctl','stop','docker.service','docker.socket','containerd.service'])
    journal.before_file(str(daemon))
    values['data-root']=str(root/'_docker')
    daemon.write_text(json.dumps(values,indent=2)+'\n');daemon.chmod(0o644)
    journal.after_file(str(daemon))
    journal.before_file(str(containerd))
    lines=text.splitlines();inserted=False
    for i,line in enumerate(lines):
        if line.lstrip().startswith('['):break
        if re.match(r'^\s*root\s*=',line):
            lines[i]='root = '+json.dumps(str(root/'_containerd'));inserted=True;break
    if not inserted:lines.insert(0,'root = '+json.dumps(str(root/'_containerd')))
    containerd.write_text('\n'.join(lines)+'\n');containerd.chmod(0o644)
    journal.after_file(str(containerd))
    for service in ('docker','containerd'):
        path=Path('/etc/systemd/system')/(service+'.service.d')/'melsankel-storage.conf'
        journal.record_created_dir(str(path.parent));path.parent.mkdir(mode=0o755,exist_ok=True)
        journal.before_file(str(path))
        path.write_text('[Unit]\nRequiresMountsFor='+cfg['storage']['mountpoint']+'\nConditionPathIsMountPoint='+cfg['storage']['mountpoint']+'\n')
        path.chmod(0o644);journal.after_file(str(path))
    quiet(['systemctl','daemon-reload'])
    quiet(['systemctl','start','containerd.service','docker.service'])
    _status('  ✓', 'Docker and containerd storage use the selected external disk.', 'success')


if __name__=='__main__':
    try:configure()
    except (OSError,ValueError,RuntimeError,subprocess.CalledProcessError) as exc:
        _error('Storage setup: '+str(exc));sys.exit(1)
