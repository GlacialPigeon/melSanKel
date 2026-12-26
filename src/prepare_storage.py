#!/usr/bin/env python3
"""Prepare user-confirmed external storage, then persist its ext4 mount."""
import os
import json
import pwd
import argparse
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from terminal_format import error as _error, heading as _heading, status as _status
from terminal_format import output as print, color

import change_journal as journal
import config_home
import host_guard
import host_storage
from setup_config import config_path, load, save

FSTAB_PATH=Path('/etc/fstab')
DEVICE_ID_ROOT='/dev/disk/by-id'

def run(*args):
    return subprocess.run(args,capture_output=True,text=True,check=True,timeout=180)


def _require_partition_tools():
    if not shutil.which('sfdisk') or not shutil.which('udevadm'):
        raise RuntimeError('sfdisk and udevadm are required to partition this disk. No disk was changed.')


def _run_sfdisk(device, plan=None):
    _require_partition_tools()
    layout='label: gpt\n'
    if plan:layout+='label-id: '+plan['disk_uuid']+'\n'
    layout+='type=0FC63DAF-8483-4772-8E79-3D69D8477DE4'
    if plan:layout+=', uuid='+plan['partition_uuid']
    layout+='\n'
    subprocess.run(['sfdisk','--wipe','always','--wipe-partitions','always',str(device)],
                   input=layout,capture_output=True,text=True,check=True,timeout=180)
    run('udevadm','settle')


def _partition(path):
    for entry in host_storage.flat_devices():
        if entry.get('path')==path:
            return entry
    raise RuntimeError('Selected partition is no longer connected.')


def _preparation_plan(storage):
    path=config_path().parent/'disk-preparation.json'
    identity={key:storage.get(key) for key in ('format_device','mountpoint','expected_size','prepare_action','expected_uuid')}
    if path.exists():
        if path.is_symlink() or path.stat().st_uid!=0 or path.stat().st_mode & 0o077:
            raise RuntimeError('Disk preparation checkpoint is not private and root-owned.')
        plan=json.loads(path.read_text())
        if plan['identity']!=identity:raise RuntimeError('A different disk preparation is already in progress.')
        return path,plan
    return path,{'identity':identity,'disk_uuid':str(uuid.uuid4()),'partition_uuid':str(uuid.uuid4()),
                 'filesystem_uuid':str(uuid.uuid4()),'started':False}


def _store_preparation(path,plan):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.disk-preparation-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(plan,stream);stream.flush();os.fsync(stream.fileno())
        os.chmod(name,0o600);os.replace(name,path)
    finally:Path(name).unlink(missing_ok=True)


def _stale_managed_fstab_entry(lines,mountpoint):
    entries=[]
    for line in lines:
        fields=line.split('#',1)[0].split()
        if len(fields)>=2 and fields[1]==mountpoint:
            entries.append(fields)
    if len(entries)!=1:return False
    fields=entries[0]
    if (len(fields)<6 or not fields[0].startswith('UUID=') or fields[2:6]!=[
            'ext4','defaults,nofail,x-systemd.device-timeout=5s','0','2']):
        return False
    old_uuid=fields[0][5:]
    if not old_uuid or any(item.get('uuid')==old_uuid for item in host_storage.flat_devices()):
        return False
    mounted=host_storage.mount_info(mountpoint)
    return mounted.get('target')!=mountpoint


def _fstab_line(uuid,mountpoint,replace_stale=False):
    target=FSTAB_PATH
    content=target.read_text() if target.exists() else ''
    lines=content.splitlines()
    found=[]
    for index,line in enumerate(lines):
        fields=line.split('#',1)[0].split()
        if len(fields)>=4 and fields[1]==mountpoint:
            found.append((index,fields))
    desired=['UUID='+uuid,mountpoint,'ext4','defaults,nofail,x-systemd.device-timeout=5s','0','2']
    if found:
        if len(found)!=1:
            raise RuntimeError('Another /etc/fstab entry already uses '+mountpoint+'. No entry was changed.')
        index,fields=found[0]
        if fields[0]!='UUID='+uuid or fields[2]!='ext4':
            if not replace_stale or not _stale_managed_fstab_entry(lines,mountpoint):
                raise RuntimeError('Another /etc/fstab entry already uses '+mountpoint+'. No entry was changed.')
            journal.before_file(str(target))
            suffix=lines[index][lines[index].find('#'):] if '#' in lines[index] else ''
            lines[index]=' '.join(desired)+(('  '+suffix) if suffix else '')
            _write_fstab(target,'\n'.join(lines)+'\n')
            journal.after_file(str(target))
            return True
        options=set(fields[3].split(','))
        if 'noauto' not in options and 'ro' not in options:return False
        journal.before_file(str(target))
        suffix=lines[index][lines[index].find('#'):] if '#' in lines[index] else ''
        lines[index]=' '.join(desired)+(('  '+suffix) if suffix else '')
        _write_fstab(target,'\n'.join(lines)+'\n')
        journal.after_file(str(target))
        return True
    journal.before_file(str(target))
    _write_fstab(target,(content+('' if not content or content.endswith('\n') else '\n'))+' '.join(desired)+'\n')
    journal.after_file(str(target))
    return True


def _write_fstab(target,content):
    before=target.stat() if target.exists() else None
    fd,name=tempfile.mkstemp(prefix='.fstab-melsankel-',dir=target.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            stream.write(content);stream.flush();os.fsync(stream.fileno())
        if before:
            os.chmod(tmp,stat.S_IMODE(before.st_mode));os.chown(tmp,before.st_uid,before.st_gid)
        os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)


def _check_clean_first_install():
    if not shutil.which('docker'):return
    result=subprocess.run(['docker','ps','-aq'],capture_output=True,text=True,check=False)
    if result.returncode:
        raise RuntimeError('Docker is installed but cannot be inspected. Check Docker, then run bash install.sh again.')
    if result.stdout.split():
        raise RuntimeError('melSanKel requires a host without Docker containers for its first installation.\n'
                           'No containers were changed. Existing Docker containers were found.')
    print('  ✓ No Docker containers found.\n',flush=True)


def _ensure_ext4_tools():
    if shutil.which('mkfs.ext4'):return
    package=subprocess.run(['dpkg-query','-W','-f=${db:Status-Status}','e2fsprogs'],
                           capture_output=True,text=True,check=False)
    journal.record_package('e2fsprogs',package.returncode==0 and package.stdout.strip()=='installed')
    run('apt-get','-o','DPkg::Lock::Timeout=300','update')
    journal.apt_before()
    run('apt-get','-o','DPkg::Lock::Timeout=300','install','-y','--no-install-recommends','e2fsprogs')
    journal.apt_after()
    journal.record_package('e2fsprogs',package.returncode==0 and package.stdout.strip()=='installed','applied')
    if not shutil.which('mkfs.ext4'):raise RuntimeError('e2fsprogs installed, but mkfs.ext4 is still unavailable.')


def _reboot_state_parent():
    username=os.environ.get('SUDO_USER','')
    if not username or username=='root':raise RuntimeError('Run disk preparation through sudo from the installing user.')
    account=pwd.getpwnam(username)
    config_dir=Path(account.pw_dir)/'.config'
    if config_dir.is_symlink() or config_dir.resolve()!=config_dir:
        raise RuntimeError('Unsafe user configuration directory.')
    if config_dir.exists() and not config_dir.is_dir():
        raise RuntimeError('User configuration path is not a directory.')
    created_config_dir=not config_dir.exists()
    if created_config_dir:
        config_dir.mkdir(mode=0o700)
        os.chown(config_dir,account.pw_uid,account.pw_gid)
    info=config_dir.stat();mode=stat.S_IMODE(info.st_mode)
    groups=set(os.getgrouplist(username,account.pw_gid))
    accessible=((info.st_uid==account.pw_uid and mode&0o100)
                or (info.st_gid in groups and mode&0o010) or mode&0o001)
    if not accessible:
        raise RuntimeError('The user cannot access '+str(config_dir)+'. Restore its ownership before preparing the disk.')
    parent=config_dir/'melsankel'
    if parent.is_symlink() or parent.resolve()!=parent:
        raise RuntimeError('Unsafe melSanKel configuration directory.')
    if parent.exists():
        if not parent.is_dir():
            raise RuntimeError('melSanKel configuration directory has unexpected ownership.')
        owner=parent.stat().st_uid
        if owner!=account.pw_uid:
            if owner!=0 or os.geteuid()!=0:
                raise RuntimeError('melSanKel configuration directory has unexpected ownership.')
            # Recover the root-owned directory left by earlier disk preparation.
            os.chown(parent,account.pw_uid,account.pw_gid)
    else:
        parent.mkdir(mode=0o700)
        os.chown(parent,account.pw_uid,account.pw_gid)
    os.chmod(parent,0o700)
    if created_config_dir:config_home.note_created_parent(parent,uid=account.pw_uid,gid=account.pw_gid)
    return account,parent


def _write_reboot_state(mountpoint,uuid_value,managed_fstab,state_file=None):
    account,parent=_reboot_state_parent()
    target=Path(state_file) if state_file else parent/'storage-reboot.json'
    if target != parent/'storage-reboot.json':
        raise RuntimeError('Unexpected storage setup state path.')
    if target.is_symlink():raise RuntimeError('Unsafe storage setup state file.')
    payload={'mountpoint':mountpoint,'uuid':uuid_value,'managed_fstab':managed_fstab,
             'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'verified':False}
    fd,name=tempfile.mkstemp(prefix='.storage-reboot-',dir=parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            json.dump(payload,stream);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        os.chmod(tmp,0o600)
        os.chown(tmp,account.pw_uid,account.pw_gid)
        os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)


def prepare(storage_override=None,early=False,state_file=None):
    cfg={} if early else load()
    storage=storage_override if storage_override is not None else cfg.get('storage',{})
    if storage.get('fstype')!='pending':return False
    if os.geteuid()!=0:raise PermissionError('External disk preparation requires sudo.')
    if early:_check_clean_first_install()
    else:host_guard.check()
    mountpoint=storage['mountpoint']
    action=storage.get('prepare_action')
    whole_disk=action=='partition-format'
    identifier=Path(storage['format_device'])
    if not str(identifier).startswith(DEVICE_ID_ROOT.rstrip('/')+'/') or not identifier.is_symlink():
        raise RuntimeError('The selected stable disk ID is unavailable. No disk was changed.')
    if whole_disk == ('-part' in identifier.name):
        raise RuntimeError('The selected stable device ID does not match the preparation plan.')
    device=identifier.resolve(strict=True)
    info=device.stat()
    if not stat.S_ISBLK(info.st_mode):raise RuntimeError('The selected path is not a block device.')
    disk_device=str(device)
    entry=_partition(disk_device)
    system_disk=host_storage.describe('/')['source']
    plan_file,plan=_preparation_plan(storage)
    resumed_partition=False
    if whole_disk and any(c.get('type')=='part' for c in entry.get('children',[])):
        if int(entry.get('size') or 0)!=storage['expected_size']:
            raise RuntimeError('The selected disk size changed. No disk was changed.')
        children=[c for c in entry['children'] if c.get('type')=='part']
        partition_id=Path(str(identifier)+'-part1')
        guid=host_storage.command('blkid','-s','PARTUUID','-o','value',str(partition_id))
        if not plan.get('started') or len(children)!=1 or guid.lower()!=plan['partition_uuid'].lower():
            raise RuntimeError('A partition appeared on the selected disk outside this preparation operation.')
        if not partition_id.is_symlink():raise RuntimeError('The prepared partition is unavailable.')
        identifier=partition_id;entry=_partition(str(identifier.resolve(strict=True)))
        whole_disk=False;resumed_partition=True;action='format'
    if whole_disk:
        if entry.get('type')!='disk':
            raise RuntimeError('The selected device is no longer a whole disk. No disk was changed.')
        if entry.get('path')==system_disk:
            raise RuntimeError('Refusing to prepare the system disk.')
        if not resumed_partition and int(entry.get('size') or 0)!=storage['expected_size']:
            raise RuntimeError('The selected disk size changed. No disk was changed.')
        if any(child.get('type')=='part' for child in entry.get('children',[])):
            raise RuntimeError('A partition appeared on the selected disk after setup. No disk was changed.')
        if entry.get('ro'):
            raise RuntimeError('The selected disk is read-only. No disk was changed.')
        if any(p for p in entry.get('mountpoints') or [] if p):
            raise RuntimeError('The selected disk is mounted. No disk was changed.')
        part_uuid=''
        current_fs='no partitions'
        already_formatted=False
    else:
        if entry.get('type')!='part':raise RuntimeError('The selected device is not a partition.')
        if entry.get('disk',{}).get('path')==system_disk:
            raise RuntimeError('Refusing to prepare a partition on the system disk.')
        if not resumed_partition and int(entry.get('size') or 0)!=storage['expected_size']:
            raise RuntimeError('The selected partition size changed. No disk was changed.')
        part_uuid=entry.get('uuid') or ''
        current_fs=entry.get('fstype') or 'no filesystem'
        label=entry.get('label') or ''
        mounted=[p for p in entry.get('mountpoints') or [] if p]
        if mounted and not (mounted==[mountpoint] and current_fs=='ext4' and label=='MELSKDATA'):
            raise RuntimeError('The selected partition is mounted. Unmount it before preparation; no disk was changed.')
        already_formatted=(plan.get('started') and current_fs=='ext4' and label=='MELSKDATA'
                           and part_uuid==plan['filesystem_uuid'])
        if not already_formatted:
            erased_for_resume=(plan.get('started') and action=='format' and current_fs in ('no filesystem','') and not part_uuid)
            if resumed_partition and current_fs in ('no filesystem','') and not part_uuid:erased_for_resume=True
            if not erased_for_resume and (current_fs!=storage['expected_fstype'] or part_uuid!=storage.get('expected_uuid','')):
                raise RuntimeError('The selected partition changed since setup. No disk was changed.')
            if action=='mount':
                if current_fs!='ext4' or not part_uuid:
                    raise RuntimeError('The selected existing filesystem changed. No disk was changed.')
            elif action!='format':
                raise RuntimeError('Unknown disk preparation action.')
    fstab=FSTAB_PATH
    existing=fstab.read_text().splitlines() if fstab.exists() else []
    collision=[line for line in existing if len(line.split('#',1)[0].split())>=2
               and line.split('#',1)[0].split()[1]==mountpoint]
    if collision:
        matches=[]
        for line in collision:
            fields=line.split('#',1)[0].split()
            matches.append(len(fields)>=4 and fields[0]=='UUID='+part_uuid and fields[2]=='ext4')
        stale_mount=_stale_managed_fstab_entry(existing,mountpoint)
        if (action in ('format','partition-format') and not already_formatted and not stale_mount) or not part_uuid or not all(matches):
            if action=='partition-format' and stale_mount:
                pass
            else:
                raise RuntimeError('The mount point already has an /etc/fstab entry. No disk was changed.')
    else:
        stale_mount=False
    mountdir=Path(mountpoint)
    mounted=host_storage.mount_info(mountpoint) if mountdir.exists() else {}
    own_mount=(part_uuid and mounted.get('target')==mountpoint and mounted.get('uuid')==part_uuid and mounted.get('fstype')=='ext4')
    if mountdir.is_symlink() or (mountdir.exists() and (not mountdir.is_dir() or (any(mountdir.iterdir()) and not own_mount))):
        raise RuntimeError('The mount directory exists and is not empty. No disk was changed.')
    if whole_disk:_require_partition_tools()
    if early:_reboot_state_parent()
    mountdir.mkdir(parents=True,exist_ok=True)
    if action in ('format','partition-format') and not plan.get('started'):
        plan['started']=True;_store_preparation(plan_file,plan)
    if whole_disk:
        _ensure_ext4_tools()
        _heading('CLEARING OLD DISK SIGNATURES')
        print('    Running wipefs on the selected whole disk ...',flush=True)
        run('wipefs','-a',str(identifier))
        _heading('CREATING ONE GPT PARTITION')
        _run_sfdisk(identifier,plan)
        partition_id=Path(str(identifier)+'-part1')
        if not partition_id.is_symlink():
            raise RuntimeError('The partition table was created, but its stable partition link did not appear. Reconnect the disk and run bash install.sh again.')
        partition_device=partition_id.resolve(strict=True)
        entry=_partition(str(partition_device))
        if (entry.get('type')!='part' or entry.get('disk',{}).get('path')!=disk_device
                or int(entry.get('size') or 0)<1):
            raise RuntimeError('The new partition could not be verified. No filesystem was created.')
        identifier=partition_id
        part_uuid=''
        already_formatted=False
    if action=='format' and not already_formatted:
        _heading('CLEARING OLD FILESYSTEM SIGNATURES')
        print('    Running wipefs on the selected partition ...',flush=True)
        run('wipefs','-a',str(identifier))
    if action in ('format','partition-format') and not already_formatted:
        _ensure_ext4_tools()
        filesystem_device=identifier.resolve(strict=True)
        filesystem_entry=_partition(str(filesystem_device))
        filesystem_size=int(filesystem_entry.get('size') or 0)
        size_label=f" · {filesystem_size/1024**3:.1f} GiB" if filesystem_size else ''
        _heading('CREATING EXT4 FILESYSTEM')
        print(f'    Formatting {color(str(filesystem_device),"cyan")}{size_label} ...',flush=True)
        run('mkfs.ext4','-F','-L','MELSKDATA','-U',plan['filesystem_uuid'],str(identifier))
    uuid_result=run('blkid','-s','UUID','-o','value',str(identifier)).stdout.strip()
    if not uuid_result:raise RuntimeError('Could not read the new filesystem UUID.')
    if action in ('format','partition-format') and uuid_result!=plan['filesystem_uuid']:
        raise RuntimeError('The prepared filesystem UUID does not match this operation.')
    _heading('CONFIGURING AUTOMATIC MOUNT')
    print('    Adding the filesystem UUID to /etc/fstab ...',flush=True)
    fstab_changed=_fstab_line(uuid_result,mountpoint,replace_stale=stale_mount)
    run('systemctl','daemon-reload')
    current=host_storage.mount_info(mountpoint)
    if current.get('uuid')!=uuid_result or current.get('fstype')!='ext4':
        print('    Mounting the selected partition ...',flush=True)
        run('mount',mountpoint)
    current=host_storage.mount_info(mountpoint)
    if current.get('target')!=mountpoint or current.get('uuid')!=uuid_result or current.get('fstype')!='ext4' or 'rw' not in current.get('options','').split(','):
        raise RuntimeError('The new ext4 mount did not verify as writable.')
    fstab_before=journal._event_for(FSTAB_PATH,'file_before')
    managed_fstab=bool(fstab_changed or fstab_before)
    if early:
        _write_reboot_state(mountpoint,uuid_result,managed_fstab,state_file)
    else:
        cfg['storage']={'mountpoint':mountpoint,'uuid':uuid_result,'fstype':'ext4',
                        'managed_fstab':managed_fstab}
        save(config_path(),cfg,replace=True)
    plan_file.unlink(missing_ok=True)
    _status('  ✓', 'Disk prepared: ext4 is mounted and writable.', 'success')
    _status('  ✓', '/etc/fstab is configured to mount it automatically.', 'success')
    return True


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--early-plan')
    parser.add_argument('--state-file')
    args=parser.parse_args()
    try:
        if args.early_plan:
            prepare(json.loads(args.early_plan),early=True,state_file=args.state_file)
        else:prepare()
    except (OSError,ValueError,RuntimeError,KeyError,subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
        _error('External storage setup: '+(str(exc) if not isinstance(exc,subprocess.CalledProcessError) else 'A storage command failed. No further installation steps were run.'))
        sys.exit(1)
