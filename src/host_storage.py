"""Disks that the owner prepared: what is there, what is ready, and the one list to choose a place from.

melSanKel never formats, partitions or mounts a disk and never writes to /etc/fstab. It says what is missing."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from terminal_format import output as print, blank_line, columns
from terminal_format import heading as _heading, status as _status
import answers
from interaction import choice as choose_number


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


IGNORED=('/dev/loop','/dev/zram','/dev/ram','/dev/sr','/dev/fd','/dev/nbd')
PLACES=('/mnt/','/media/')
SMALLEST=1024**3  # the small partitions that Windows and firmware make are not worth a line


def _holds_system(item):
    return any(target=='/' or str(target).startswith('/boot') for target in item.get('mountpoints') or []) or any(_holds_system(child) for child in item.get('children',[]))


def _ends(item):
    """What can hold files: the partitions of a disk, or the disk itself when it has none."""
    children=item.get('children') or []
    if not children or any(item.get('mountpoints') or []):yield item
    for child in children:yield from _ends(child)


def _look_at(item,filesystems):
    """(the mounted folder, what is missing). Exactly one of the two."""
    kind=item.get('fstype') or ''
    targets=[target for target in item.get('mountpoints') or [] if target]
    if not kind:return '','not formatted'
    if kind not in filesystems:return '',kind+', ext4 is needed'
    if not targets:return '','not mounted'
    good=[target for target in targets if target.startswith(PLACES)]
    if not good:return '',f'mounted in {targets[0]}, a folder under /mnt or /media is needed'
    plain=[target for target in good if re.fullmatch(r'/[A-Za-z0-9_./-]+',target)]
    if not plain:return '',f'mounted in {good[0]}, a name without spaces and special characters is needed'
    problem=''
    for target in plain:
        info=mount_info(target)
        if info.get('target')!=target or not info.get('uuid'):problem=problem or 'not mounted'
        elif item.get('ro') or 'ro' in info.get('options','').split(','):problem=problem or f'mounted in {target}, but read-only'
        elif not persistent_mount(info):problem=problem or f'mounted in {target}, but not in /etc/fstab'
        else:return target,''
    return '',problem


def disks(filesystems=('ext4',)):
    """(ready, not ready) places besides the disk of the system. A partition beside the system is a place too when it is ready."""
    ready,waiting,seen=[],[],set()
    for device in block_devices():
        if device.get('type')!='disk' or not device.get('path') or device['path'].startswith(IGNORED) or not int(device.get('size') or 0):continue
        system=_holds_system(device)
        for item in _ends(device):
            path,size=item.get('path') or '',int(item.get('size') or 0)
            if not path or path in seen or item.get('fstype')=='swap':continue
            seen.add(path)
            place,missing=_look_at(item,filesystems)
            usage=None
            if place:
                try:usage=shutil.disk_usage(place)
                except OSError:missing=f'mounted in {place}, but it cannot be read'
            if usage:
                info=mount_info(place)
                ready.append({'path':place,'source':path,'uuid':info['uuid'],'fstype':info.get('fstype') or item['fstype'],'total':usage.total,'free':usage.free})
            elif not system and size>=SMALLEST:waiting.append({'source':path,'uuid':item.get('uuid') or '','size':size,'missing':missing})
    return ready,waiting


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


def _disk_warnings(disk):
    """The disk holds the data of the services: say so when it is an SD card or small (16.2)."""
    from host_checks import disk_warnings
    for warning in disk_warnings(disk['kind'],disk['size']):
        _status('  !',warning,'warning')


def connection(transport):
    """How a disk is connected, written as people know it: `USB`, `SATA`, `NVMe`."""
    return {'nvme':'NVMe'}.get(transport,transport.upper() if transport in ('usb','sata','ata','sas','mmc') else transport)


def _system_disk_line(system):
    capacity=f"{system['size']/1024**3:.1f} GiB, " if system['size'] else ''
    kind=' '.join(part for part in (connection(system['transport']),system['kind']) if part)
    print(f'  System disk    {kind} · {capacity}{shutil.disk_usage("/").free/1024**3:.1f} GiB free')


# --- The one list to choose a place from ---------------------------------------------------------

AGAIN=object()
RULES=('is formatted as ext4','is mounted in a folder under /mnt or /media','is mounted after every restart (/etc/fstab, best with the option nofail)')


def space(size):
    return f'{size/1024**4:.1f} TiB' if size>=1024**4 else f'{size/1024**3:.1f} GiB'


def rows(ready,notes=()):
    """Options for `pick` from the ready disks. `notes`: what to say under a disk, as {its folder: [texts]}."""
    width=max((len(item['path']) for item in ready),default=0)
    return [(item['path'],f"{item['path'].ljust(width)}   {space(item['total'])}, {space(item['free'])} free",dict(notes).get(item['path'],[])) for item in ready]


def here(free):
    return f'On the disk of this server, {space(free)} free'


def _show_waiting(waiting):
    print('  Not ready:')
    width,size=max(len(item['source']) for item in waiting),max(len(space(item['size'])) for item in waiting)
    columns([(f"{item['source'].ljust(width)}   {space(item['size']).rjust(size)}",item['missing']) for item in waiting],indent='    ')
    blank_line()
    print('  A disk is ready when it:')
    for rule in RULES:print('    - '+rule)
    print('  melSanKel never formats or mounts a disk.')
    blank_line()


def pick(options,filesystems=('ext4',)):
    """Ask for a place. `options(ready)` gives [(value, label, notes)]; the disks that are not ready are shown with the reason.

    A disk can be prepared in another window: the list is made again, so nothing has to be started anew."""
    while True:
        ready,waiting=disks(filesystems)
        listed=options(ready)+([(AGAIN,'Check the disks again',())] if waiting else [])
        for number,(_,label,notes) in enumerate(listed,1):
            print(f'  [{number}] {label}')
            for note in notes:print('      '+note)
        blank_line()
        if waiting:_show_waiting(waiting)
        value=listed[int(choose_number([str(number) for number in range(1,len(listed)+1)]))-1][0]
        if value is not AGAIN:return value
        blank_line()


# --- Where the data of the services goes -----------------------------------------------------------

_chosen=None  # in the first setup the other questions come before the settings are saved


def data_disk():
    """The folder of the disk that holds the data, or '' when that is the disk of the system."""
    if _chosen is not None:return _chosen
    import setup_config
    try:return setup_config.load().get('storage',{}).get('mountpoint','')
    except (OSError,ValueError,RuntimeError,KeyError):return ''


def _result(folder,storage):
    global _chosen
    _chosen=storage.get('mountpoint','')
    docker=folder+'/_docker'
    if not storage:docker=(command('docker','info','--format','{{.DockerRootDir}}') if shutil.which('docker') else '') or '/var/lib/docker'
    print('  Data folder    '+folder)
    print('  Docker data    '+docker)
    _disk_warnings(describe(storage.get('mountpoint') or '/'))
    return folder,storage


def show_saved(folder,storage):
    """The section STORAGE when the choice was made in an earlier run of the setup: the same lines as the first time."""
    _heading('STORAGE')
    _system_disk_line(describe('/'))
    _result(folder,storage)


def _prepared(ready,waiting):
    """The place of the prepared answers `storage` and `storage_disk`; None when it has to be asked, '' is the disk of the system."""
    place=answers.pick('storage',('system','external'))
    if place is None:return None
    answers.record('storage',('system','external')[int(place)-1])
    if place=='1':return ''
    wanted=answers.lookup('storage_disk')
    if wanted is None:
        if not ready:raise answers.AnswerError('storage: no disk is ready for the data. '+_reasons(waiting))
        return None
    def same(item):
        return wanted in (item.get('path'),item['source'],item['uuid']) or wanted.startswith('/dev/') and Path(wanted).resolve()==Path(item['source']).resolve()
    found=next((item for item in ready if same(item)),None)
    if found:
        answers.record('storage_disk',wanted)
        return found['path']
    unready=next((item for item in waiting if same(item)),None)
    raise answers.AnswerError(f"storage_disk: {wanted} is not ready: {unready['missing']}." if unready else 'storage_disk: no disk that is ready matches '+wanted+'. '+_reasons(waiting))


def _reasons(waiting):
    return ' '.join(f"{item['source']}: {item['missing']}." for item in waiting) or 'This server has no other disk.'


def choose():
    """Returns (data folder, storage settings). Without another disk nothing is asked."""
    _heading('STORAGE')
    _system_disk_line(describe('/'))
    ready,waiting=disks()
    place=_prepared(ready,waiting)
    if place is None and (ready or waiting):
        blank_line()
        print('  Where should your data go?')
        print('  This is everything the services keep: files, documents, databases and Docker.')
        blank_line()
        place=pick(lambda found:[('',here(shutil.disk_usage('/').free),()),*rows(found)])
        answers.record('storage','external' if place else 'system')
        blank_line()
    if not place:return _result('/opt/stacks',{})
    info=mount_info(place)
    answers.record('storage_disk',info['uuid'])
    return _result(place+'/melSanKel',{'mountpoint':place,'uuid':info['uuid'],'fstype':'ext4'})


def verify(config):
    storage=config.get('storage',{})
    mount=storage.get('mountpoint')
    if not mount:return
    info=mount_info(mount)
    if info.get('target')!=mount or info.get('uuid')!=storage['uuid'] or info.get('fstype')!='ext4':
        raise StorageUnavailable('The selected data disk is not mounted at its saved location. Mount it, then continue with:')
    if 'rw' not in info.get('options','').split(',') or not persistent_mount(info):
        raise RuntimeError('The data disk requires a writable, persistent /etc/fstab mount.')
