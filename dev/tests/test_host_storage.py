#!/usr/bin/env python3
"""Storage menu distinguishes the system disk from a separate data disk."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
import host_storage

devices=[
 {'path':'/dev/sda1','disk':{'path':'/dev/sda'},'mountpoints':['/mnt/system-data']},
 {'path':'/dev/sdb1','disk':{'path':'/dev/sdb'},'mountpoints':['/mnt/other-data']},
]
with patch.object(host_storage,'flat_devices',return_value=devices), \
     patch.object(host_storage,'mount_info',side_effect=[
         {'source':'/dev/sda1','target':'/mnt/system-data','fstype':'ext4','uuid':'a'},
         {'source':'/dev/sdb1','target':'/mnt/other-data','fstype':'ext4','uuid':'b'},
     ]), patch.object(host_storage,'persistent_mount',return_value=True):
    mounts=host_storage.external_mounts(exclude_disk='/dev/sda')
    assert [item['path'] for item in mounts]==['/mnt/other-data']

lsblk={'blockdevices':[
 {'type':'disk','path':'/dev/sdb','children':[{'type':'part','path':'/dev/sdb2','fstype':'ext4'}]},
 {'type':'disk','path':'/dev/sda','tran':'usb','model':'USB DISK','children':[
  {'type':'part','path':'/dev/sda1','fstype':'vfat','mountpoints':[],'uuid':'B4A0-4B25'}]},
 {'type':'disk','path':'/dev/zram0','tran':None,'model':'zram0','children':[]},
]}
with patch.object(host_storage,'block_devices',return_value=lsblk['blockdevices']):
    extra=host_storage.additional_disks('/dev/sdb')
    assert len(extra)==1 and extra[0]['path']=='/dev/sda'
    assert extra[0]['partitions'][0]['fstype']=='vfat'

system={'source':'/dev/sdb','kind':'SSD','transport':'usb','size':256*1024**3}
with patch.object(host_storage,'describe',return_value=system), \
     patch.object(host_storage,'external_mounts',return_value=[] ) as external, \
     patch.object(host_storage,'additional_disks',return_value=[]), \
     patch.object(host_storage,'command',return_value=''), \
     patch.object(host_storage.shutil,'which',return_value=None), \
     patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)), \
     patch('builtins.input') as prompt:
    from contextlib import redirect_stdout
    from io import StringIO
    output=StringIO()
    with redirect_stdout(output):path,storage=host_storage.choose('Raspberry Pi 4')
    external.assert_called_once_with(exclude_disk='/dev/sdb')
    prompt.assert_not_called()
    assert path=='/opt/stacks' and storage=={}
    assert 'Data folder    /opt/stacks\n' in output.getvalue() and 'Docker data    /var/lib/docker\n' in output.getvalue(), output.getvalue()
    assert 'GiB free\n' in output.getvalue()
    assert 'Choice [' not in output.getvalue()
    assert 'Use a separate mounted external disk' not in output.getvalue()

# A second run of the setup, with the choice already saved, shows the same section and nothing else.
with patch.object(host_storage,'describe',return_value=system), \
     patch.object(host_storage.shutil,'which',return_value=None), \
     patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)):
    again=StringIO()
    with redirect_stdout(again):host_storage.show_saved('/opt/stacks',{})
    assert again.getvalue()==output.getvalue(),again.getvalue()
    external_run=StringIO()
    with redirect_stdout(external_run):host_storage.show_saved('/mnt/data/melSanKel',{'mountpoint':'/mnt/data'})
    assert 'Data folder    /mnt/data/melSanKel\n' in external_run.getvalue() and '/opt/stacks' not in external_run.getvalue(),external_run.getvalue()

with patch.object(host_storage,'_heading',side_effect=lambda title: print(f'COLOR[{title}]')):
    with patch.object(host_storage,'describe',return_value=system), \
         patch.object(host_storage,'external_mounts',return_value=[{'path':'/mnt/backup','fstype':'ext4','persistent':True,'read_only':False,'uuid':'b','source':'/dev/sdc1'}]), \
         patch.object(host_storage,'additional_disks',return_value=[{'path':'/dev/sdc','transport':'usb','model':'Backup SSD','size':64*1024**3,'partitions':[{'path':'/dev/sdc1','fstype':'ext4','mountpoints':['/mnt/backup'],'uuid':'b','read_only':False,'size':64*1024**3,'stable_id':'/dev/disk/by-id/usb-backup-part1'}]}]), \
         patch.object(host_storage,'command',return_value=''), \
         patch.object(host_storage.shutil,'which',return_value=None), \
         patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)), \
         patch('builtins.input',side_effect=['2','1']):
        output=StringIO()
        with redirect_stdout(output):path,storage=host_storage.choose()
        assert path=='/mnt/backup/melSanKel'
        assert storage=={'mountpoint':'/mnt/backup','uuid':'b','fstype':'ext4'}
        assert 'COLOR[STORAGE]' in output.getvalue()
        assert 'Pause setup' not in output.getvalue()
        assert '[3]' not in output.getvalue()

unready=[{
         'path':'/dev/sda','transport':'usb','model':'USB DISK','size':32*1024**3,
         'partitions':[{'path':'/dev/sda1','fstype':'vfat','mountpoints':[],'uuid':'B4A0-4B25','read_only':False,
                        'size':32*1024**3,'stable_id':'/dev/disk/by-id/usb-test-part1'}]}]
with patch.object(host_storage,'describe',return_value=system), \
     patch.object(host_storage,'external_mounts',return_value=[]), \
     patch.object(host_storage,'additional_disks',return_value=unready), \
     patch.object(host_storage,'command',return_value=''), \
     patch.object(host_storage.shutil,'which',return_value=None), \
     patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)), \
     patch('builtins.input',return_value='1') as prompt:
    output=StringIO()
    with redirect_stdout(output):path,storage=host_storage.choose()
    prompt.assert_called_once()
    assert path=='/opt/stacks' and storage=={}
    assert '/dev/sda1 · vfat · not mounted' in output.getvalue()
    assert '/dev/sda · 32.0 GiB · USB · USB DISK\n' in output.getvalue(),output.getvalue()
    assert 'Select disk for Docker data?' in output.getvalue()

with patch.object(host_storage,'describe',return_value=system), \
     patch.object(host_storage,'external_mounts',return_value=[]), \
     patch.object(host_storage,'additional_disks',return_value=unready), \
     patch.object(host_storage,'command',return_value=''), \
     patch.object(host_storage.shutil,'which',return_value=None), \
     patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)), \
     patch('builtins.input',side_effect=['2','1','1']):
    output=StringIO()
    with redirect_stdout(output):path,storage=host_storage.choose()
    assert path=='/mnt/melsankel/melSanKel'
    assert storage['fstype']=='pending' and storage['prepare_action']=='format'
    assert storage['format_device']=='/dev/disk/by-id/usb-test-part1'
    assert storage['expected_device']=='/dev/sda1' and storage['expected_fstype']=='vfat'
    assert 'SELECTED PARTITION' in output.getvalue()
    assert 'Size         32.0 GiB' in output.getvalue()
    assert '32.0 GiB may fill quickly with Docker images and app data.' in output.getvalue()
    assert 'All data on /dev/sda1 will be erased.' in output.getvalue()
    assert 'create ext4 and add its UUID to /etc/fstab' in output.getvalue()
    assert '[1] /dev/sda · vfat · 32.0 GiB · needs preparation' in output.getvalue()

with patch.object(host_storage,'describe',return_value=system), \
     patch.object(host_storage,'external_mounts',return_value=[]), \
     patch.object(host_storage,'additional_disks',return_value=unready), \
     patch.object(host_storage,'command',return_value=''), \
     patch.object(host_storage.shutil,'which',return_value=None), \
     patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)), \
     patch('builtins.input',side_effect=['2','1','2']):
    output=StringIO()
    try:
        with redirect_stdout(output):host_storage.choose()
    except host_storage.SetupRestart:
        pass
    else:raise AssertionError('Cancel should return to the initial setup wizard.')
    assert 'Cancel and return to initial setup' in output.getvalue()
    assert 'No disk changes or configuration were made.' in output.getvalue()

# A disk may stand in fstab under any name that mount knows (found on the Debian VM: LABEL= was not recognised).
import tempfile
whole={'type':'disk','path':'/dev/sdb','fstype':'ext4','uuid':'aa-11','label':'backup','mountpoints':['/mnt/backup']}
part={'type':'part','path':'/dev/sdc1','fstype':'ext4','uuid':'bb-22','label':'my disk','partuuid':'cc-33','partlabel':'copies','mountpoints':['/mnt/other']}
drives=[whole,{'type':'disk','path':'/dev/sdc','children':[part]}]
def lasting(name,item,options='defaults,nofail',drives=drives):
    with tempfile.TemporaryDirectory() as temp, patch.object(host_storage,'block_devices',return_value=drives):
        table=Path(temp)/'fstab';target=item['mountpoints'][0]
        table.write_text(f'{name} {target} ext4 {options} 0 2\n')
        return host_storage.persistent_mount({'target':target,'fstype':'ext4','uuid':item['uuid'],'source':item['path']},table)
for name in ('LABEL=backup','LABEL="backup"','UUID=aa-11','UUID=AA-11','/dev/sdb'):assert lasting(name,whole),name
for name in ('LABEL=my\\040disk','PARTUUID=CC-33','PARTLABEL=copies','UUID=bb-22'):assert lasting(name,part),name
for name in ('LABEL=other','LABEL=','LABEL=Backup','PARTLABEL=copies','UUID=bb-22','backup'):assert not lasting(name,whole),name
assert not lasting('LABEL=backup',whole,'defaults,noauto')
assert not lasting('LABEL=backup',whole,drives=[*drives,{**whole,'path':'/dev/sdd','uuid':'dd'}]),'two disks with the same name'
# A virtual disk does not say how it is connected (finding 66).
with patch.object(host_storage,'block_devices',return_value=[{'path':'/dev/sdb','type':'disk','tran':None,'model':'Virtual Disk','size':60*1024**3}]), \
     patch.object(host_storage,'describe',return_value={**system,'source':'/dev/sda'}), \
     patch.object(host_storage,'external_mounts',return_value=[]), \
     patch.object(host_storage,'command',return_value=''), \
     patch.object(host_storage.shutil,'which',return_value=None), \
     patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)), \
     patch('builtins.input',return_value='1'):
    output=StringIO()
    with redirect_stdout(output):host_storage.choose()
    assert '/dev/sdb · 60.0 GiB · Virtual Disk\n' in output.getvalue() and 'unknown' not in output.getvalue(),output.getvalue()


# A file system on the whole disk, without partitions, is not an empty disk (finding 67).
for fstype,shown,detected in (('ext4','ext4 without partitions, it may hold data','ext4 without partitions, it may hold data'),('','no partitions','None detected')):
    with patch.object(host_storage,'describe',return_value=system), patch.object(host_storage,'external_mounts',return_value=[]), \
         patch.object(host_storage,'block_devices',return_value=[{'type':'disk','path':'/dev/sdd','size':64*1024**3,'model':'Old disk','tran':'sata','fstype':fstype or None}]), \
         patch.object(host_storage,'command',return_value=''), patch.object(host_storage.shutil,'which',return_value=None), \
         patch.object(host_storage.shutil,'disk_usage',return_value=SimpleNamespace(free=220*1024**3)), patch('builtins.input',side_effect=['2','1']):
        output=StringIO()
        with redirect_stdout(output):
            try:host_storage.choose()
            except RuntimeError as error:assert 'No stable device ID' in str(error)
        assert f'      {shown}\n' in output.getvalue() and f'[1] /dev/sdd · Old disk · {shown} · 64.0 GiB' in ' '.join(output.getvalue().split()),output.getvalue()
    assert host_storage.without_partitions({'fstype':fstype})==shown

print('HOST STORAGE TEST OK: disk selection, explicit format confirmation, pending ext4 plan, and no-disk default')
