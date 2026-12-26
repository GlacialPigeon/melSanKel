"""Disk preparation checkpoint; never reboots by itself."""
import json
import os
import subprocess
import shlex
import sys
from pathlib import Path
from setup_config import load,config_path,_boot_id,_write_storage_state
import host_storage
from terminal_format import command_block,error as _error,heading
from terminal_format import output as print


def checkpoint(prepare=False):
    cfg=load();storage=cfg.get('storage',{})
    if not storage:return
    state_file=config_path().parent/'storage-reboot.json'
    state=json.loads(state_file.read_text()) if state_file.exists() else None
    if state:
        if state['boot_id']==_boot_id() and not state.get('verified'):
            reboot();raise SystemExit(3)
        host_storage.verify(cfg)
        if not state.get('verified'):
            if not host_storage.persistent_mount(host_storage.mount_info(storage['mountpoint'])):
                raise RuntimeError('The data disk is not persistently mounted.')
            state['verified']=True;_write_storage_state(state_file,state)
        return
    if not prepare:return
    from prepare_storage import prepare as prepare_disk
    prepare_disk()
    cfg=load();storage=cfg['storage']
    state={'mountpoint':storage['mountpoint'],'uuid':storage['uuid'],'boot_id':_boot_id(),'verified':False}
    _write_storage_state(state_file,state)
    if os.geteuid()==0:os.chown(state_file,cfg['system']['uid'],cfg['system']['gid'])
    reboot();raise SystemExit(3)


def reboot():
    heading('EXTERNAL DISK · REBOOT REQUIRED')
    print('  Reboot to verify the automatic mount:\n')
    command_block('sudo reboot')
    print('\n  Reconnect and continue from the project directory:\n')
    cfg=load()
    command_block('ssh '+cfg['system']['username']+'@'+cfg['network']['host_ip'],
                  'cd '+shlex.quote(str(Path(__file__).resolve().parents[1])),'bash install.sh continue')


if __name__=='__main__':
    try:checkpoint(len(sys.argv)>1 and sys.argv[1]=='prepare')
    except (OSError,ValueError,RuntimeError,subprocess.CalledProcessError) as exc:
        _error('Storage check: '+str(exc))
        if getattr(exc,'commands',None):command_block(*exc.commands,file=sys.stderr)
        sys.exit(1)
