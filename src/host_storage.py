"""Read-only disk detection and verification of user-prepared persistent mounts."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from terminal_format import output as print, color as _color
from terminal_format import heading as _heading, status as _status
import answers
from interaction import ask, choice as choose_number


class SetupPaused(Exception):
    """Setup was deliberately paused for a manual host preparation step."""


class SetupRestart(Exception):
    """Restart the first-run wizard after the user cancels a selection."""


class StorageUnavailable(RuntimeError):
    commands=('bash install.sh continue',)


def command(*args):
    try:
        result=subprocess.run(args,capture_output=True,text=True,timeout=15)
        return result.stdout.strip() if result.returncode==0 else ''
    except (OSError,subprocess.TimeoutExpired):return ''


def mount_info(path):
    output=command('findmnt','--json','--target',str(path),'--output','SOURCE,TARGET,FSTYPE,UUID,OPTIONS')
    entries=json.loads(output or '{"filesystems":[]}').get('filesystems',[])
    return entries[0] if len(entries)==1 else {}


def block_devices():
    output=command('lsblk','--json','--bytes','--output','NAME,PATH,TYPE,TRAN,ROTA,SIZE,FSTYPE,UUID,LABEL,PARTUUID,PARTLABEL,MOUNTPOINTS,MODEL,RO')
    return json.loads(output or '{"blockdevices":[]}').get('blockdevices',[])


def flat_devices(items=None,parent=None):
    for item in block_devices() if items is None else items:
        entry={**item,'disk':parent or item}
        yield entry
        yield from flat_devices(item.get('children',[]),parent or item)


def additional_disks(exclude_path):
    """List physical disks other than the one holding the running system."""
    result=[]
    by_id=Path('/dev/disk/by-id')
    def stable_id(path,partition):
        aliases=[]
        if by_id.is_dir():
            for alias in by_id.iterdir():
                if ('-part' in alias.name)!=partition:continue
                try:
                    if alias.resolve()==Path(path).resolve():aliases.append(str(alias))
                except OSError:pass
        aliases.sort(key=lambda item:(not Path(item).name.startswith('usb-'),item))
        return aliases[0] if aliases else ''
    for disk in block_devices():
        path=disk.get('path','')
        if (disk.get('type')!='disk' or not path or path==exclude_path
                or path.startswith(('/dev/loop','/dev/zram','/dev/ram','/dev/sr'))):
            continue
        partitions=[]
        for part in disk.get('children',[]):
            if part.get('type')!='part':continue
            part_path=part.get('path') or '/dev/'+part.get('name','')
            partitions.append({'path':part.get('path') or part.get('name','unknown'),
                               'fstype':part.get('fstype') or 'no filesystem',
                               'mountpoints':[p for p in part.get('mountpoints') or [] if p],
                               'uuid':part.get('uuid') or '', 'read_only':bool(part.get('ro')),
                               'size':int(part.get('size') or 0),'stable_id':stable_id(part_path,True)})
        result.append({'path':path,'transport':disk.get('tran') or '',
                       'model':(disk.get('model') or '').strip(),'size':int(disk.get('size') or 0),
                       'read_only':bool(disk.get('ro')),'stable_id':stable_id(path,False),
                       'fstype':disk.get('fstype') or '','partitions':partitions})
    return result


def describe(path):
    mount=mount_info(path)
    device=next((item for item in flat_devices() if item.get('path')==mount.get('source','').split('[')[0]),{})
    disk=device.get('disk',device)
    source=disk.get('path') or mount.get('source','unknown')
    kind='SD card' if str(source).startswith('/dev/mmcblk') else 'HDD' if disk.get('rota') in (True,1) else 'SSD' if disk.get('rota') in (False,0) else 'unknown storage'
    transport=disk.get('tran') or ''
    capacity=disk.get('size')
    return {'mount':mount,'kind':kind,'transport':transport,'model':(disk.get('model') or '').strip(),
            'size':int(capacity) if capacity else 0,'source':source}


def _named_device(source):
    """The path of the one device that a name in fstab stands for (`LABEL=backup`), or ''. A name that two disks share stands for none."""
    kind,_,value=source.partition('=')
    if kind not in ('LABEL','UUID','PARTLABEL','PARTUUID'):return ''
    plain=str.lower if kind.endswith('UUID') else str
    wanted=plain(value.strip('"'))
    found={item.get('path') for item in flat_devices() if wanted and plain(item.get(kind.lower()) or '')==wanted}
    return (found.pop() or '') if len(found)==1 else ''


def persistent_mount(info,fstab=Path('/etc/fstab')):
    target=info.get('target')
    if target=='/':return True
    if not target or not fstab.is_file():return False
    def unescape(value):
        return re.sub(r'\\([0-7]{3})',lambda match:chr(int(match.group(1),8)),value)
    for line in fstab.read_text().splitlines():
        fields=line.split('#',1)[0].split()
        if len(fields)<4:continue
        source,mount,kind,options=map(unescape,fields[:4])
        if mount!=target or kind!=info.get('fstype'):continue
        if 'noauto' in options.split(',') and 'x-systemd.automount' not in options:continue
        actual=info.get('source','').split('[')[0]
        match=source==actual or (source.startswith('UUID=') and source[5:]==info.get('uuid'))
        if not match and source.startswith('/dev/') and actual.startswith('/dev/'):
            match=Path(source).resolve()==Path(actual).resolve()
        if not match and actual:match=_named_device(source)==actual
        if match:return True
    return False


def external_mounts(exclude_disk=''):
    result=[]
    for item in flat_devices():
        disk=item.get('disk',item)
        if exclude_disk and disk.get('path')==exclude_disk:continue
        for target in item.get('mountpoints') or []:
            if not target or target=='/' or target.startswith(('/boot','/run','/var/lib')):continue
            if not (target.startswith('/mnt/') or target.startswith('/media/')):continue
            info=mount_info(target)
            result.append({'path':target,'fstype':item.get('fstype') or 'unknown',
                           'persistent':persistent_mount(info),'read_only':bool(item.get('ro')),
                           'uuid':info.get('uuid') or '', 'source':info.get('source') or ''})
    return result


def _system_disk_warnings(system):
    """The system disk holds the Docker data: say so when it is an SD card or small (16.2)."""
    from host_checks import disk_warnings
    for warning in disk_warnings(system['kind'],system['size']):
        _status('  !',warning,'warning')


def without_partitions(disk):
    """A file system can lie on the whole disk. Without a word about it such a disk looks empty (finding 67)."""
    return f"{disk['fstype']} without partitions, it may hold data" if disk.get('fstype') else 'no partitions'


def connection(transport):
    """How a disk is connected, written as people know it: `USB`, `SATA`, `NVMe`."""
    return {'nvme':'NVMe'}.get(transport,transport.upper() if transport in ('usb','sata','ata','sas','mmc') else transport)


def _system_disk_line(system):
    capacity=f"{system['size']/1024**3:.1f} GiB, " if system['size'] else ''
    kind=' '.join(part for part in (connection(system['transport']),system['kind']) if part)
    print(f'  System disk    {kind} · {capacity}{shutil.disk_usage("/").free/1024**3:.1f} GiB free')


def show_saved(folder,storage):
    """The section STORAGE when the choice was made in an earlier run of the setup: the same lines as the first time."""
    system=describe('/')
    _heading('STORAGE')
    _system_disk_line(system)
    if not storage:
        _on_system_disk(system)
        return
    print('  Data folder    '+folder)
    print('  Docker data    '+folder+'/_docker')


def _on_system_disk(system):
    docker=command('docker','info','--format','{{.DockerRootDir}}') if shutil.which('docker') else ''
    print('  Data folder    /opt/stacks')
    print('  Docker data    '+(docker or '/var/lib/docker'))
    _system_disk_warnings(system)
    return '/opt/stacks',{}


def choose(model=''):
    system=describe('/')
    _heading('STORAGE')
    _system_disk_line(system)
    hardware=additional_disks(system['source'])
    disks=external_mounts(exclude_disk=system['source'])
    ready=[item for item in disks if item['fstype']=='ext4' and item['persistent']
           and not item['read_only'] and item['uuid']]
    if hardware:
        _heading('ADDITIONAL DISK DETECTED')
        for disk in hardware:
            capacity=f"{disk['size']/1024**3:.1f} GiB" if disk['size'] else ''
            label=' · '.join(value for value in (capacity,connection(disk['transport']),disk['model']) if value)  # a virtual disk does not say how it is connected
            print(f"    {_color(disk['path'], 'cyan')} · {label or 'additional disk'}")
            for part in disk['partitions']:
                mounts=', '.join(part['mountpoints']) or 'not mounted'
                print(f"      {_color(part['path'], 'cyan')} · {part['fstype']} · {mounts}")
            if not disk['partitions']:
                print('      '+without_partitions(disk))
        print('\n  Select disk for Docker data?')
        options=(('1','Use system disk'),('2','Use external disk'))
        for number,label in options:print(f'    [{number}] {label}')
        allowed=tuple(number for number,_ in options)
        choice=_storage_choice(allowed)
        if choice=='1':
            return _on_system_disk(system)
        candidates=[]
        represented=set()
        for disk in hardware:
            for part in disk['partitions']:
                mounted=next((item for item in disks if item['source'].split('[')[0]==part['path']),None)
                if mounted:
                    candidates.append({**mounted,'device':part,'label':disk['path'],
                                       'display_size':disk['size'],'display_device':disk['path']})
                    represented.add(mounted['source'].split('[')[0])
                else:
                    candidates.append({'path':part['path'],'fstype':part['fstype'],
                                       'persistent':False,'read_only':part['read_only'],
                                       'uuid':part['uuid'],'source':part['path'],
                                       'device':part,'label':disk['path'],
                                       'display_size':disk['size'],'display_device':disk['path']})
            if not disk['partitions']:
                mounted=next((item for item in disks
                              if item['source'].split('[')[0]==disk['path']),None)
                if mounted:
                    candidates.append({**mounted,'device':None,'label':disk['path'],
                                       'display_size':disk['size'],'display_device':disk['path']})
                    represented.add(mounted['source'].split('[')[0])
                else:
                    model=disk['model'] or disk['transport']
                    label=disk['path']+(' · '+model if model else '')
                    whole={'path':disk['path'],'size':disk['size'],'stable_id':disk['stable_id'],
                           'read_only':disk['read_only'],'whole_disk':True}
                    candidates.append({'path':disk['path'],'fstype':'no partitions',
                                       'persistent':False,'read_only':disk['read_only'],
                                       'uuid':'','source':disk['path'],'device':whole,
                                       'kind':'whole_disk','label':label,'shown':without_partitions(disk),
                                       'display_size':disk['size'],'display_device':disk['path']})
        candidates.extend({**item,'device':None,'label':item['path']} for item in disks
                          if item['source'].split('[')[0] not in represented)
        if not candidates:
            print('  This disk has no detected partition. Create a partition first, then run')
            from terminal_format import command_block
            command_block('bash install.sh')
            print('  again.')
            print('  Setup paused; no configuration has been saved.')
            raise SetupPaused()
    else:
        if not ready:
            return _on_system_disk(system)
        print('\n  Select disk for Docker data?')
        print('    [1] Use system disk')
        print('    [2] Use external disk')
        choice=_storage_choice(('1','2'))
        if choice=='1':
            return _on_system_disk(system)
        candidates=[{**item,'device':None,'label':item['path']} for item in ready]
    _heading('AVAILABLE EXTERNAL DISKS')
    for n,item in enumerate(candidates,1):
        is_ready=item['fstype']=='ext4' and item['persistent'] and not item['read_only'] and item['uuid']
        size=item.get('display_size') or (item['device']['size'] if item.get('device') else 0)
        capacity=f" · {size/1024**3:.1f} GiB" if size else ''
        print(f"    [{n}] {item['label']} · {item.get('shown') or item['fstype']}{capacity} · {'ready' if is_ready else 'needs preparation'}")
    print()
    value=_disk_number(candidates)
    selected=candidates[int(value)-1]
    is_ready=(selected['fstype']=='ext4' and selected['persistent']
              and not selected['read_only'] and selected['uuid'])
    if is_ready:
        return selected['path'].rstrip('/')+'/melSanKel',{
            'mountpoint':selected['path'],'uuid':selected['uuid'],'fstype':'ext4'}
    if not selected.get('device'):
        raise RuntimeError('Prepare this disk as ext4, mount it read/write and add its automatic mount to /etc/fstab. Then run bash install.sh.')
    part=selected['device']
    if selected.get('kind')=='whole_disk':
        if part['read_only']:
            raise RuntimeError('The selected disk is read-only. No disk changes were made.')
        if not part['stable_id']:
            raise RuntimeError(f"No stable device ID was found for {part['path']}; automatic disk preparation cannot continue safely.")
        if not str(part['stable_id']).startswith('/dev/disk/by-id/') or '-part' in Path(part['stable_id']).name:
            raise RuntimeError('The selected whole-disk ID is not safe for preparation.')
        size_gib=part['size']/1024**3 if part['size'] else 0
        _heading('SELECTED DISK')
        print(f"    Device       {part['path']}")
        print(f"    Size         {size_gib:.1f} GiB")
        print('    Partitions   '+('None detected' if selected['shown']=='no partitions' else selected['shown']))
        if size_gib and size_gib<64:
            _heading('CAPACITY NOTE')
            print(f'    {size_gib:.1f} GiB may fill quickly with Docker images and app data.')
        _heading('FORMATTING')
        print(f"    All data on {part['path']} will be erased.")
        print('    melSanKel will create one GPT partition, format it as ext4, '
              'and configure its UUID for automatic mounting in /etc/fstab.')
        print('\n    [1] Create partition and use this disk')
        print('    [2] Cancel and return to initial setup')
        confirm=_erase_confirmation(part['stable_id'],part['path'])
        if confirm!='1':
            print('\n  Cancelled. No disk changes or configuration were made.')
            raise SetupRestart()
        mountpoint='/mnt/melsankel'
        values={'mountpoint':mountpoint,'fstype':'pending','prepare_action':'partition-format',
                'format_device':part['stable_id'],'expected_device':part['path'],
                'display_device':part['path'],
                'expected_fstype':'no partitions','expected_uuid':'','expected_size':part['size']}
        print('\n  NEXT: PREPARE THE DISK')
        print('    melSanKel will check for existing Docker containers before changing the disk.')
        print('    The disk will receive one ext4 partition and an automatic mount.')
        print('    Administrator access is required for these disk changes.')
        return mountpoint+'/melSanKel',values
    if not part['stable_id']:
        print(f"  No stable device ID was found for {part['path']}; automatic formatting cannot continue safely.")
        print('  Prepare and mount it manually, or choose the system disk on the next run.')
        print('  Setup paused; no configuration has been saved.')
        raise SetupPaused()
    if part['mountpoints'] or part['read_only']:
        print('  This partition is mounted or read-only. Unmount it manually before automatic preparation.')
        print('  Setup paused; no configuration has been saved.')
        raise SetupPaused()
    if part['fstype']=='ext4' and part['uuid']:
        action='mount'
        _heading('SELECTED PARTITION')
        print(f"    Device       {part['path']}\n    Size         {part['size']/1024**3:.1f} GiB\n    Filesystem   ext4\n\n  Existing data will be kept.")
    else:
        action='format'
        size_gib=part['size']/1024**3 if part['size'] else 0
        _heading('SELECTED PARTITION')
        print(f"    Device       {part['path']}")
        print(f"    Size         {size_gib:.1f} GiB")
        print(f"    Filesystem   {part['fstype']}")
        print('    State        Not mounted')
        if size_gib and size_gib<64:
            _heading('CAPACITY NOTE')
            print(f'    {size_gib:.1f} GiB may fill quickly with Docker images and app data.')
        _heading('FORMATTING')
        print(f'    All data on {part["path"]} will be erased.')
        print('    melSanKel will create ext4 and add its UUID to /etc/fstab.')
        print('\n    [1] Format and use this partition')
        print('    [2] Cancel and return to initial setup')
        confirm=_erase_confirmation(part['stable_id'],part['path'])
        if confirm!='1':
            print('\n  Cancelled. No disk changes or configuration were made.')
            raise SetupRestart()
    mountpoint='/mnt/melsankel'
    values={'mountpoint':mountpoint,'fstype':'pending','prepare_action':action,
            'format_device':part['stable_id'],'expected_device':part['path'],
            'display_device':selected.get('display_device',part['path']),
            'expected_fstype':part['fstype'],'expected_uuid':part['uuid'],
            'expected_size':part['size']}
    print('\n  NEXT: PREPARE THE DISK')
    print('    melSanKel will check for existing Docker containers, then prepare this partition.')
    if action=='format':
        print('    This erases the selected partition and creates an automatic ext4 mount.')
    else:
        print('    Existing files will be kept; melSanKel will configure its automatic mount.')
    print('    Administrator access is required for these disk changes.')
    return mountpoint+'/melSanKel',values


def _storage_choice(allowed):
    """1 system disk, 2 external disk: prepared answer `storage` or the question."""
    prepared=answers.pick('storage',('system','external'))
    if prepared is not None:
        answers.record('storage',('system','external')[int(prepared)-1])
        return prepared
    return choose_number(allowed)


def _disk_number(candidates):
    """The number of the chosen disk: a prepared `storage_disk` (by-id path, device path or UUID) or the question."""
    wanted=answers.lookup('storage_disk')
    if wanted is not None:
        for number,item in enumerate(candidates,1):
            device=item.get('device') or {}
            names={item.get('path'),item.get('uuid'),item.get('label'),device.get('path'),device.get('stable_id'),device.get('uuid')}
            if wanted in names-{None,''}:
                answers.record('storage_disk',wanted)
                return str(number)
        raise answers.AnswerError('storage_disk: no available external disk matches '+wanted+'.')
    return ask('disk number from the list',check=lambda entry:None if entry.isdigit() and 1<=int(entry)<=len(candidates) else 'choose a listed disk number.')


def _erase_confirmation(stable_id,path):
    """'1' to go on. A prepared `confirm_erase` must be the exact /dev/disk/by-id/... of the disk; a different one stops."""
    given=answers.lookup('confirm_erase')
    if given is not None:
        if given!=stable_id:
            raise answers.AnswerError(f'confirm_erase: {given} is not the device that would be erased ({path}, {stable_id}). Nothing was changed.')
        print(f'  Erase confirmed by the prepared answers: {stable_id}')
        return '1'
    return choose_number(yes_no=True)


def verify(config):
    storage=config.get('storage',{})
    if storage.get('fstype')=='pending':return
    mount=storage.get('mountpoint')
    if not mount:return
    info=mount_info(mount)
    if info.get('target')!=mount or info.get('uuid')!=storage['uuid'] or info.get('fstype')!='ext4':
        raise StorageUnavailable('The selected data disk is not mounted at its saved location. Mount it, then continue with:')
    if 'rw' not in info.get('options','').split(',') or not persistent_mount(info):
        raise RuntimeError('The data disk requires a writable, persistent /etc/fstab mount.')
