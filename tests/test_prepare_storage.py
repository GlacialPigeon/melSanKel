#!/usr/bin/env python3
"""Mocked storage-format workflow verifies guards and operation ordering."""
import sys
import os
import stat
import tempfile
import subprocess
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import prepare_storage as ps

real_stat=Path.stat
def checkpoint_stat(path,*args,**kwargs):
    info=real_stat(path,*args,**kwargs)
    if path.name=='disk-preparation.json':
        # The workflow runs as an ordinary user; model the root-owned checkpoint
        # alongside the already mocked root-only storage commands.
        return SimpleNamespace(st_mode=info.st_mode,st_uid=0)
    return info

with tempfile.TemporaryDirectory(prefix='melsankel-prepare-storage-') as tmp:
    base=Path(tmp);by_id=base/'by-id';by_id.mkdir();device=base/'sda1';device.touch()
    home=base/'user-home';home.mkdir()
    account=SimpleNamespace(pw_dir=str(home),pw_uid=os.getuid(),pw_gid=os.getgid())
    with patch.dict(os.environ,{'SUDO_USER':'gregor'}),patch.object(ps.pwd,'getpwnam',return_value=account), \
         patch.object(ps.os,'getgrouplist',return_value=[account.pw_gid]):
        ps._write_reboot_state('/mnt/melsankel','11111111-2222-4333-8444-555555555555',True)
    config_dir=home/'.config'
    app_dir=config_dir/'melsankel'
    state=app_dir/'storage-reboot.json'
    assert config_dir.stat().st_uid==os.getuid() and stat.S_IMODE(config_dir.stat().st_mode)==0o700
    assert app_dir.stat().st_uid==os.getuid() and stat.S_IMODE(app_dir.stat().st_mode)==0o700
    assert state.stat().st_uid==os.getuid() and stat.S_IMODE(state.stat().st_mode)==0o600
    marker=app_dir/'.created-config-parent'  # ~/.config was created here, so reset removes it again (U5)
    assert marker.is_file() and marker.stat().st_uid==os.getuid() and stat.S_IMODE(marker.stat().st_mode)==0o600
    state.unlink();marker.unlink();app_dir.rmdir();config_dir.rmdir()

    alias=by_id/'usb-test-part1';alias.symlink_to(device)
    mount=base/'mnt'/'melsankel';fstab=base/'fstab';fstab.write_text('# original fstab\n')
    config={'paths':{'stacks_dir':str(mount/'melSanKel')},'storage':{
        'mountpoint':str(mount),'fstype':'pending','prepare_action':'format',
        'format_device':str(alias),'expected_device':'/dev/sda1','expected_fstype':'vfat',
        'expected_uuid':'B4A0-4B25','expected_size':4096}}
    entry={'path':str(device),'type':'part','size':4096,'fstype':'vfat','uuid':'B4A0-4B25',
           'label':'','mountpoints':[],'disk':{'path':'/dev/sda'}}
    commands=[]
    def fake_run(*args):
        commands.append(args)
        event_order.append(args[0])
        return subprocess.CompletedProcess(args,0,stdout='NEW-UUID\n' if args[0]=='blkid' else '',stderr='')
    mount_states=[{'target':'/','uuid':'root','fstype':'ext4','options':'rw,relatime'},
                  {'target':str(mount),'uuid':'NEW-UUID','fstype':'ext4','options':'rw,relatime'}]
    event_order=[]
    with patch.object(ps,'FSTAB_PATH',fstab),patch.object(ps,'DEVICE_ID_ROOT',str(by_id)), \
         patch.object(ps,'load',return_value=config.copy()),patch.object(ps,'config_path',return_value=base/'config.toml'), \
         patch.object(ps,'save') as save,patch.object(ps,'run',side_effect=fake_run), \
         patch.object(ps,'_ensure_ext4_tools') as ensure_ext4_tools, \
         patch.object(ps.uuid,'uuid4',return_value='NEW-UUID'), \
         patch.object(ps.os,'geteuid',return_value=0),patch.object(ps.stat,'S_ISBLK',return_value=True), \
         patch.object(ps.host_guard,'check',side_effect=lambda:event_order.append('host-check')), \
         patch.object(ps,'_partition',return_value=entry), \
         patch.object(ps.host_storage,'describe',return_value={'source':'/dev/sdb'}), \
         patch.object(ps.host_storage,'mount_info',side_effect=lambda _:mount_states.pop(0)), \
         patch.object(ps.journal,'before_file',side_effect=lambda _:event_order.append('journal-before')), \
         patch.object(ps.journal,'after_file',side_effect=lambda _:event_order.append('journal-after')), \
         patch.object(ps.journal,'_event_for',return_value=None):
        assert ps.prepare() is True
        ensure_ext4_tools.assert_called_once_with()
        assert [command[0] for command in commands]==['wipefs','mkfs.ext4','blkid','systemctl','mount']
        assert commands[0][1:]==('-a',str(alias))
        assert commands[1][1:]==('-F','-L','MELSKDATA','-U','NEW-UUID',str(alias))
        assert event_order.index('host-check')<event_order.index('wipefs')<event_order.index('mkfs.ext4')
        assert event_order.index('mkfs.ext4')<event_order.index('journal-before')
        assert 'UUID=NEW-UUID '+str(mount)+' ext4 defaults,nofail,x-systemd.device-timeout=5s 0 2' in fstab.read_text()
        saved=save.call_args.args[1]
        assert saved['storage']=={'mountpoint':str(mount),'uuid':'NEW-UUID','fstype':'ext4','managed_fstab':True}

    changed={**entry,'fstype':'ntfs','uuid':'CHANGED'}
    with patch.object(ps,'load',return_value=config.copy()),patch.object(ps,'DEVICE_ID_ROOT',str(by_id)), \
         patch.object(ps.os,'geteuid',return_value=0),patch.object(ps.stat,'S_ISBLK',return_value=True), \
         patch.object(ps.host_guard,'check'),patch.object(ps,'_partition',return_value=changed), \
         patch.object(ps.host_storage,'describe',return_value={'source':'/dev/sdb'}),patch.object(ps,'run') as run:
        try:ps.prepare()
        except RuntimeError as exc:assert 'changed since setup' in str(exc)
        else:raise AssertionError('Changed filesystem must not be formatted.')
        run.assert_not_called()
    # Whole-disk flow creates one partition, formats it, and verifies the UUID mount.
    whole_disk=base/'sda';whole_disk.touch()
    whole_id=by_id/'usb-test-disk';whole_id.symlink_to(whole_disk)
    partition_id=Path(str(whole_id)+'-part1');partition_id.symlink_to(device)
    mount=base/'mnt'/'partition-format'
    fstab=base/'fstab-whole';fstab.write_text('# original fstab\n')
    whole_cfg={'paths':{'stacks_dir':str(mount/'melSanKel')},'storage':{
        'mountpoint':str(mount),'fstype':'pending','prepare_action':'partition-format',
        'format_device':str(whole_id),'expected_device':'/dev/sda','expected_fstype':'no partitions',
        'expected_uuid':'','expected_size':8192}}
    disk_entry={'path':str(whole_disk),'type':'disk','size':8192,'children':[],
                'ro':False,'mountpoints':[]}
    new_partition={'path':str(device),'type':'part','size':7168,'fstype':'','uuid':'',
                   'label':'','mountpoints':[],'disk':{'path':str(whole_disk)}}
    sfdisk_calls=[]
    def fake_whole_run(*args):
        commands.append(args);event_order.append(args[0])
        return subprocess.CompletedProcess(args,0,stdout='WHOLE-UUID\n' if args[0]=='blkid' else '',stderr='')
    def fake_sfdisk(args,**kwargs):
        sfdisk_calls.append((args,kwargs));event_order.append('sfdisk')
        return subprocess.CompletedProcess(args,0,stdout='',stderr='')
    commands.clear();event_order.clear()
    mount_states=[{'target':'/','uuid':'root','fstype':'ext4','options':'rw,relatime'},
                  {'target':str(mount),'uuid':'WHOLE-UUID','fstype':'ext4','options':'rw,relatime'}]
    with patch.object(ps,'FSTAB_PATH',fstab),patch.object(ps,'DEVICE_ID_ROOT',str(by_id)), \
         patch.object(ps,'load',side_effect=lambda:deepcopy(whole_cfg)),patch.object(ps,'config_path',return_value=base/'config.toml'), \
         patch.object(ps,'save') as save,patch.object(ps,'run',side_effect=fake_whole_run), \
         patch.object(ps.uuid,'uuid4',return_value='WHOLE-UUID'), \
         patch.object(ps.subprocess,'run',side_effect=fake_sfdisk),patch.object(ps,'_ensure_ext4_tools'), \
         patch.object(ps.shutil,'which',return_value='/usr/sbin/sfdisk'), \
         patch.object(ps.os,'geteuid',return_value=0),patch.object(ps.stat,'S_ISBLK',return_value=True), \
         patch.object(ps.host_guard,'check',side_effect=lambda:event_order.append('host-check')), \
         patch.object(ps,'_partition',side_effect=[disk_entry,new_partition,new_partition]), \
         patch.object(ps.host_storage,'describe',return_value={'source':'/dev/sdb'}), \
         patch.object(ps.host_storage,'mount_info',side_effect=lambda _:mount_states.pop(0)), \
         patch.object(ps.journal,'before_file',side_effect=lambda _:event_order.append('journal-before')), \
         patch.object(ps.journal,'after_file',side_effect=lambda _:event_order.append('journal-after')), \
         patch.object(ps.journal,'_event_for',return_value=None):
        assert ps.prepare() is True
        assert [call[0] for call in sfdisk_calls][0][:2]==['sfdisk','--wipe']
        assert 'label: gpt' in sfdisk_calls[0][1]['input']
        assert [command[0] for command in commands]==[
            'wipefs','udevadm','mkfs.ext4','blkid','systemctl','mount']
        assert commands[0][1:]==('-a',str(whole_id))
        assert commands[2][1:]==('-F','-L','MELSKDATA','-U','WHOLE-UUID',str(partition_id))
        assert event_order.index('host-check')<event_order.index('wipefs')<event_order.index('sfdisk')
        assert event_order.index('sfdisk')<event_order.index('mkfs.ext4')
        assert 'UUID=WHOLE-UUID '+str(mount)+' ext4 defaults,nofail,x-systemd.device-timeout=5s 0 2' in fstab.read_text()
        assert save.call_args.args[1]['storage']=={
            'mountpoint':str(mount),'uuid':'WHOLE-UUID','fstype':'ext4','managed_fstab':True}

    # Missing partition tools must fail before wipefs or a persistent operation starts.
    empty_fstab=base/'fstab-missing-tools';empty_fstab.write_text('')
    for missing in ('sfdisk','udevadm'):
        missing_cfg=deepcopy(whole_cfg)
        missing_cfg['storage']['mountpoint']=str(base/('missing-'+missing))
        with patch.object(ps,'FSTAB_PATH',empty_fstab),patch.object(ps,'DEVICE_ID_ROOT',str(by_id)), \
             patch.object(ps,'load',return_value=missing_cfg),patch.object(ps,'config_path',return_value=base/'config.toml'), \
             patch.object(ps.os,'geteuid',return_value=0),patch.object(ps.stat,'S_ISBLK',return_value=True), \
             patch.object(ps.host_guard,'check'),patch.object(ps,'_partition',return_value=disk_entry), \
             patch.object(ps.host_storage,'describe',return_value={'source':'/dev/sdb'}), \
             patch.object(ps.host_storage,'mount_info',return_value={}), \
             patch.object(ps.shutil,'which',side_effect=lambda name:None if name==missing else '/usr/bin/'+name), \
             patch.object(ps,'run') as run,patch.object(ps,'_store_preparation') as checkpoint:
            try:ps.prepare()
            except RuntimeError as exc:assert 'No disk was changed' in str(exc)
            else:raise AssertionError('Missing partition tools accepted')
            run.assert_not_called();checkpoint.assert_not_called()

    # Recheck that a target which became the system disk is rejected before writes.
    with patch.object(ps,'load',side_effect=lambda:deepcopy(whole_cfg)),patch.object(ps,'DEVICE_ID_ROOT',str(by_id)), \
         patch.object(ps.os,'geteuid',return_value=0),patch.object(ps.stat,'S_ISBLK',return_value=True), \
         patch.object(ps.host_guard,'check'),patch.object(ps,'_partition',return_value=disk_entry), \
         patch.object(ps.host_storage,'describe',return_value={'source':str(whole_disk)}), \
         patch.object(ps,'run') as run:
        try:ps.prepare()
        except RuntimeError as exc:assert 'system disk' in str(exc)
        else:raise AssertionError('The system disk must never be prepared.')
        run.assert_not_called()

    # A crash after mkfs must neither erase nor format the owned filesystem again.
    resume_mount=base/'mnt'/'resume';resume_fstab=base/'fstab-resume';resume_fstab.write_text('')
    resume_cfg=deepcopy(config);resume_cfg['storage']['mountpoint']=str(resume_mount)
    resume_cfg['paths']['stacks_dir']=str(resume_mount/'melSanKel')
    with patch.object(ps,'config_path',return_value=base/'config.toml'):
        plan_file,plan=ps._preparation_plan(resume_cfg['storage'])
        plan.update(started=True,filesystem_uuid='RECOVERED-UUID');ps._store_preparation(plan_file,plan)
    formatted={**entry,'fstype':'ext4','uuid':'RECOVERED-UUID','label':'MELSKDATA'}
    def resume_run(*args):
        commands.append(args)
        return subprocess.CompletedProcess(args,0,stdout='RECOVERED-UUID\n' if args[0]=='blkid' else '')
    commands.clear()
    states=[{}, {'target':str(resume_mount),'uuid':'RECOVERED-UUID','fstype':'ext4','options':'rw'}]
    with patch.object(ps,'FSTAB_PATH',resume_fstab),patch.object(ps,'DEVICE_ID_ROOT',str(by_id)), \
         patch.object(Path,'stat',checkpoint_stat), \
         patch.object(ps,'load',return_value=resume_cfg),patch.object(ps,'config_path',return_value=base/'config.toml'), \
         patch.object(ps,'save'),patch.object(ps,'run',side_effect=resume_run), \
         patch.object(ps.os,'geteuid',return_value=0),patch.object(ps.stat,'S_ISBLK',return_value=True), \
         patch.object(ps.host_guard,'check'),patch.object(ps,'_partition',return_value=formatted), \
         patch.object(ps.host_storage,'describe',return_value={'source':'/dev/sdb'}), \
         patch.object(ps.host_storage,'mount_info',side_effect=lambda _:states.pop(0)), \
         patch.object(ps.journal,'before_file'),patch.object(ps.journal,'after_file'),patch.object(ps.journal,'_event_for',return_value=None):
        assert ps.prepare()
    assert not any(call[0] in ('wipefs','mkfs.ext4') for call in commands)
    assert not plan_file.exists()

    # Recognize a partition from this exact interrupted whole-disk operation.
    resume_cfg=deepcopy(whole_cfg);resume_cfg['storage']['mountpoint']=str(base/'mnt/whole-resume')
    resume_cfg['paths']['stacks_dir']=resume_cfg['storage']['mountpoint']+'/melSanKel'
    resume_mount=Path(resume_cfg['storage']['mountpoint']);resume_fstab.write_text('')
    with patch.object(ps,'config_path',return_value=base/'config.toml'):
        plan_file,plan=ps._preparation_plan(resume_cfg['storage'])
        plan.update(started=True,filesystem_uuid='RECOVERED-UUID');ps._store_preparation(plan_file,plan)
    partition={**new_partition,'fstype':'ext4','uuid':'RECOVERED-UUID','label':'MELSKDATA'}
    states=[{}, {'target':str(resume_mount),'uuid':'RECOVERED-UUID','fstype':'ext4','options':'rw'}]
    commands.clear()
    with patch.object(ps,'FSTAB_PATH',resume_fstab),patch.object(ps,'DEVICE_ID_ROOT',str(by_id)), \
         patch.object(Path,'stat',checkpoint_stat), \
         patch.object(ps,'load',return_value=resume_cfg),patch.object(ps,'config_path',return_value=base/'config.toml'), \
         patch.object(ps,'save'),patch.object(ps,'run',side_effect=resume_run), \
         patch.object(ps.os,'geteuid',return_value=0),patch.object(ps.stat,'S_ISBLK',return_value=True), \
         patch.object(ps.host_guard,'check'),patch.object(ps,'_partition',side_effect=[{**disk_entry,'children':[partition]},partition]), \
         patch.object(ps.host_storage,'command',return_value=plan['partition_uuid']), \
         patch.object(ps.host_storage,'describe',return_value={'source':'/dev/sdb'}), \
         patch.object(ps.host_storage,'mount_info',side_effect=lambda _:states.pop(0)), \
         patch.object(ps.journal,'before_file'),patch.object(ps.journal,'after_file'),patch.object(ps.journal,'_event_for',return_value=None):
        assert ps.prepare()
    assert not any(call[0] in ('wipefs','mkfs.ext4','sfdisk') for call in commands)

print('PREPARE STORAGE TEST OK: explicit partition and whole-disk flows, guard checks, UUID mount and changed-device refusal')
