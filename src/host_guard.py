"""Refuse existing foreign containers; identify ours by labels and journal."""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from setup_config import load
import change_journal as journal
from terminal_format import error


def check():
    if not shutil.which('docker'):return
    listed=subprocess.run(['docker','ps','-aq'],capture_output=True,text=True)
    if listed.returncode:
        raise RuntimeError('Docker is installed but cannot be inspected. Check its system service and resume.')
    ids=listed.stdout.split()
    if not ids:return
    response=subprocess.run(['docker','inspect',*ids],capture_output=True,text=True,check=True)
    root=Path(load()['paths']['stacks_dir']).resolve()
    foreign=[]
    for container in json.loads(response.stdout):
        labels=container.get('Config',{}).get('Labels') or {}
        slug=labels.get('io.melsankel.app','')
        compose=root/slug/'compose.yaml'
        owned=(labels.get('io.melsankel.managed')=='true'
               and slug and '/' not in slug and '..' not in slug
               and labels.get('com.docker.compose.project')=='mlsk-'+slug
               and labels.get('com.docker.compose.project.working_dir')==str(root/slug)
               and journal.compose_verified(compose))
        if not owned:foreign.append(container.get('Name','unknown').lstrip('/'))
    if foreign:
        raise RuntimeError('melSanKel requires a host without running Docker containers for its first installation.\n'
                           'No containers were changed.\nExisting foreign containers (including stopped): '+', '.join(foreign))


if __name__=='__main__':
    try:check()
    except (OSError,RuntimeError,ValueError,subprocess.CalledProcessError) as exc:
        error(str(exc));sys.exit(1)
