"""Encrypted full backups: key, destinations, staging, archive, upload, retention and restore tests.

The settings and their rules are in `backup_settings`, the questions in `backup_configure`, the run
(`backup now`, `rotate-key`) in `backup_run` and the replacement of all data in `backup_restore`.
"""
import contextlib
import datetime as dt
import errno
import fcntl
import hashlib
import io
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from terminal_format import blank_line, error as _error, format_time, heading, status as _status
from terminal_format import output as print

from setup_config import load, config_path
import backup_inventory
import backup_archive
import backup_settings
import checks_wait
from interaction import Paused, ask, paused
import plugins
import rclone_config

ARCHIVE_RE=re.compile(r'^melsankel-(\d{8}T\d{6}Z)-full\.tar\.gz\.age$')
_CONTEXT = None


@contextlib.contextmanager
def context(folder, config, config_file=None):
    """Private bootstrap context before the active installation exists."""
    global _CONTEXT
    previous = _CONTEXT
    _CONTEXT = (Path(folder), config, config_file)
    try:
        yield
    finally:
        _CONTEXT = previous


def root():
    return (_CONTEXT[0] if _CONTEXT else Path(load()['paths']['stacks_dir'])).resolve()


CHECKS=b'checks'
CHECKS_WAIT=60


class LockBusy(RuntimeError):
    """Another operation holds the lock. `checks` is true for the short host checks, which are not worth reporting as busy."""

    def __init__(self,checks):
        super().__init__('Another melSanKel maintenance operation is running.')
        self.checks=checks


def _take_lock(fd,wait):
    """Take the lock now, or wait for it while only the host checks hold it (a few seconds, every five minutes)."""
    end=time.monotonic()+wait;said=False
    while True:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);return
        except BlockingIOError:pass
        checks=os.pread(fd,16,0)==CHECKS
        if not checks or time.monotonic()>=end:raise LockBusy(checks)
        if not said:
            print('  The host checks are running. Waiting until they finish ...',file=sys.stderr,flush=True);said=True
        time.sleep(0.2)


@contextlib.contextmanager
def operation_lock(checks=False,wait=CHECKS_WAIT):
    """One maintenance operation at a time. `checks` marks a short read-only holder: others wait for it up to `wait` seconds.
    Checks that had to wait for another operation run as soon as it ends."""
    started=time.time()
    path=root()/'_lab/operation.lock'
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    if os.geteuid()==0:
        cfg=configured()['system'];os.fchown(fd,cfg['uid'],cfg['gid'])
    held=False
    try:
        with os.fdopen(fd,'r+b',buffering=0) as lock:
            _take_lock(lock.fileno(),wait)
            held=True
            os.ftruncate(lock.fileno(),0)
            if checks:os.pwrite(lock.fileno(),CHECKS,0)
            yield
    finally:
        if held and not checks and os.geteuid()==0:checks_wait.run_now(started)


def configured():
    return _CONTEXT[1] if _CONTEXT else load()


def public_path():
    return root() / '_lab' / 'backup-recipient.txt'


def verified_marker():
    return public_path().with_name('backup-key-verified')


def settings_path():
    return root() / '_lab' / 'backup-settings.json'


def pending_path():
    return root() / '_lab' / 'backup-pending.json'


def _run(*args, input=None):
    return subprocess.run(args, input=input, text=True, capture_output=True, check=True).stdout.strip()


def atomic_text(path,value,mode=0o600):
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            stream.write(value);stream.flush();os.fsync(stream.fileno())
        os.chmod(tmp,mode);os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)


# --- Recovery key -------------------------------------------------------------------------------

def recipient(key):
    if not key.startswith('AGE-SECRET-KEY-1'):
        raise ValueError('Invalid recovery key.')
    return _run('age-keygen', '-y', '-', input=key+'\n')


def generate_key():
    """A new recovery key and its public half. Nothing is saved: the caller does that after the owner confirmed it."""
    output=_run('age-keygen')
    key=next(line for line in output.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
    return key,recipient(key)


def key_problem(key,public=None):
    """None when the key belongs to this installation, else what was checked."""
    try:
        wanted=public if public is not None else public_path().read_text().strip()
        if recipient(key)==wanted:return None
    except (ValueError,subprocess.CalledProcessError):
        return 'this is not a valid recovery key. It starts with AGE-SECRET-KEY-1.'
    except OSError:
        return 'no recovery key is set up yet.'
    return 'this key does not match this installation. Check that you copied all of it.'


def enter_key(prompt='recovery key'):
    return ask(prompt,secret=True,check=key_problem)


# --- Settings and destinations ------------------------------------------------------------------

def settings():
    return backup_settings.load(settings_path())


def selected():
    """The chosen destinations; empty when backups are not set up (10.2)."""
    return backup_settings.selected(settings()) if settings_path().exists() else []


def remotes():
    return [name for name in selected() if name!='local']


# What a service, a program or a destination can say. Whoever works on several of them catches these for each one, so that one that fails
# does not take the others away.
FAILS=(OSError,RuntimeError,ValueError,subprocess.SubprocessError)
HOLDS='backup-holds.json'


class LocalUnavailable(RuntimeError):
    """The local folder cannot be used now. `short` says the same after the name of the destination."""
    def __init__(self,text,short):
        super().__init__(text)
        self.short=short


def local_directory():
    data=settings()
    local=data.get('local')
    if not local:
        raise RuntimeError('No local backup folder is set up. Add one with: mlsk backup configure')
    path=Path(local['path'])
    changed=LocalUnavailable('The local backup folder is missing or has changed: '+str(path),f'it is missing or has changed ({path})')
    try:backup_inventory.check_mount(path,local['mount'])
    except RuntimeError:
        disk=local['mount'].get('target') or '/'
        if disk=='/':raise changed from None
        raise LocalUnavailable(f'The disk for the backups is not connected ({disk}).',f'its disk is not connected ({disk})') from None
    if path.is_symlink() or path.resolve()!=path.absolute() or not path.is_dir():raise changed
    return path


def staging_directory():
    """Where the archives are: the local folder, or a private folder of its own without one (40.2)."""
    return local_directory() if settings().get('local') else private_staging()


def place_for_archive():
    """(folder for a new archive, why it is not the local folder or None). A disk that is gone or broken must not take the backup away
    from the other destinations: the archive is then made on this server and deleted when they have it."""
    if not settings().get('local'):return private_staging(),None
    try:
        path=local_directory()
        try:
            with tempfile.TemporaryFile(dir=path) as probe:
                probe.write(b'0');probe.flush();os.fsync(probe.fileno())
        except OSError as error:
            if error.errno not in (errno.ENOSPC,errno.EDQUOT):  # a full disk has a message of its own
                raise LocalUnavailable(f'The local backup folder cannot be written: {error.strerror}.',f'it cannot be written ({error.strerror})') from None
        return path,None
    except LocalUnavailable as error:
        if not remotes():raise
        return private_staging(),error


def no_room(directory,needed):
    """Why the new archive does not fit into the local folder, or None. Only when there is another place for it: another destination that
    wants it, and for a full disk a server with a disk of its own."""
    if not remotes() or not settings().get('local'):return None
    limit=settings().get('limits',{}).get('local',0)
    if limit and local_usage(directory)+needed>limit:
        return LocalUnavailable('The local space limit is reached; existing copies were kept.','the space limit is reached; existing backups were kept')
    if shutil.disk_usage(directory).free<needed and directory.stat().st_dev!=private_staging().stat().st_dev:
        return LocalUnavailable('There is not enough free space in the local backup folder.','there is not enough free space on its disk')
    return None


def waiting_archive(name):
    """An archive that did not reach every destination yet: in the local folder, or on this server when the disk was gone then."""
    try:folders=[staging_directory()]
    except RuntimeError:folders=[]
    return next((folder/name for folder in [*folders,root()/'_lab/staging'] if (folder/name).is_file()),None)


def private_staging():
    path=root()/'_lab/staging'
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    if os.geteuid()==0:
        account=pwd.getpwnam(configured()['system']['username']);os.chown(path,account.pw_uid,account.pw_gid)
    path.chmod(0o700)
    return path


def target(name):
    """The plugin of a remote destination (src/backup_targets/)."""
    if name not in backup_settings.REMOTES:
        raise ValueError('Unknown backup destination.')
    return plugins.get('backup_targets',name)


def remote_path(name):
    return target(name).remote_path(root())


def location(name, folder=None, data=None):
    """Where the copies of a destination are, in words and not in the rclone form (T20)."""
    folder = Path(folder) if folder else root()
    if name == 'local':
        data = data or backup_settings.load(folder / '_lab/backup-settings.json')
        return (data.get('local') or {}).get('path', '')
    return target(name).location(folder)


def rclone_argv(*args):
    prefix=['sudo','-H','-u',configured()['system']['username']] if os.geteuid()==0 else []
    return prefix+['rclone','--config',str(rclone_config.config_path(root())),*args,
                   '--contimeout','15s','--timeout','2m','--retries','2']


def rclone(*args, capture=False):
    result=subprocess.run(rclone_argv(*args),capture_output=True,text=True)
    if result.returncode:
        remote=next((str(arg) for arg in args if str(arg).startswith('melsankel_')),'')
        raise RuntimeError(rclone_config.reason(result.stderr,rclone_config.host_of(root(),remote),rclone_config.reasons_of(remote)))
    return result.stdout if capture else None


def remote_digest(target):
    digest=hashlib.sha256()
    with subprocess.Popen(rclone_argv('cat',target),stdout=subprocess.PIPE,stderr=subprocess.PIPE) as process:
        for part in iter(lambda:process.stdout.read(1024*1024),b''):
            digest.update(part)
        process.stderr.read()
    if process.returncode!=0:
        raise RuntimeError('Remote backup verification failed.')
    return digest.hexdigest()


def _share_with_user(path):
    if os.geteuid()==0:
        user=pwd.getpwnam(configured()['system']['username'])
        os.chown(path,user.pw_uid,user.pw_gid)
    os.chmod(path,0o600)


def reachable(name):
    """True when a destination answers now (used before a key rotation and by the weekly check)."""
    try:
        if name=='local':local_directory()
        else:rclone('lsf',remote_path(name),'--max-depth','1')
        return True
    except (OSError,ValueError,RuntimeError,json.JSONDecodeError):
        # A new Drive folder does not exist before the first copy: the listing of its parent works instead.
        try:
            rclone('lsd',remote_path(name).split(':',1)[0]+':')
            return True
        except (OSError,ValueError,RuntimeError):return False


def forget_remote(name):
    """Remove the saved connection of a destination: its login, token or password (43.2 point 3)."""
    import configparser
    path=rclone_config.config_path(root())
    config=configparser.ConfigParser(interpolation=None)
    if path.exists():
        config.read(path);config.remove_section('melsankel_'+name)
        temp=path.with_name('.rclone.conf.tmp')
        with temp.open('w') as stream:config.write(stream)
        temp.chmod(0o600);temp.replace(path)
    target(name).forget(root())


# --- Tests of one destination -------------------------------------------------------------------

def test_local(key):
    path=local_directory()
    with tempfile.TemporaryDirectory(prefix='.melsankel-test-',dir=path) as tmp:
        destination=Path(tmp)/'probe.age'
        marker=os.urandom(64)
        subprocess.run(['age','-r',public_path().read_text().strip(),'-o',str(destination)],input=marker,capture_output=True,check=True)
        result=subprocess.run(['age','-d','-i','-',str(destination)],input=(key+'\n').encode(),capture_output=True,check=True)
        if result.stdout!=marker:
            raise RuntimeError('The local folder did not return the test data unchanged.')


def test_remote(name,key):
    """Upload and actually decrypt a round-trip test from one destination."""
    label=backup_settings.LABELS[name]
    remote=remote_path(name)
    marker=os.urandom(64)
    raw=io.BytesIO()
    with tarfile.open(fileobj=raw,mode='w:gz') as test_tar:
        info=tarfile.TarInfo('recovery-test.bin')
        info.size=len(marker)
        test_tar.addfile(info,io.BytesIO(marker))
    with tempfile.TemporaryDirectory(prefix='melsankel-remote-test-') as tmp:
        folder=Path(tmp)
        if os.geteuid()==0:
            user=pwd.getpwnam(configured()['system']['username'])
            os.chown(folder,user.pw_uid,user.pw_gid)
        local=folder/'test.tar.gz.age'
        returned=folder/'returned.tar.gz.age'
        subprocess.run(['age','-r',public_path().read_text().strip(),'-o',str(local)],
                       input=raw.getvalue(),capture_output=True,check=True)
        _share_with_user(local)
        target=remote+'/test-'+os.urandom(8).hex()+'.age'
        rclone('mkdir',remote)
        successful=False
        try:
            rclone('copyto',str(local),target)
            rclone('copyto',target,str(returned))
            clear=subprocess.run(['age','-d','-i','-',str(returned)],input=(key+'\n').encode(),
                                 capture_output=True,check=True)
            with tarfile.open(fileobj=io.BytesIO(clear.stdout),mode='r:gz') as test_tar:
                restored=test_tar.extractfile('recovery-test.bin').read()
            if restored!=marker:
                raise RuntimeError(f'{label}: the data that came back differs from the test data.')
            successful=True
        finally:
            try:rclone('deletefile',target)
            except RuntimeError:
                if successful:raise RuntimeError(f'{label}: the test file could not be deleted.') from None


# --- Upload and retention -----------------------------------------------------------------------

def upload(path, name):
    label=backup_settings.LABELS[name]
    remote=remote_path(name)
    check=Path(str(path)+'.sha256')
    _share_with_user(path);_share_with_user(check)
    target=remote+'/'+path.name
    rclone('mkdir',remote)  # somebody may have deleted the folder on the share
    limit=settings().get('limits',{}).get(name,0)
    if limit:
        size=json.loads(rclone('size',remote,'--json',capture=True))['bytes']
        if size+path.stat().st_size+check.stat().st_size>limit:
            raise RuntimeError(f'{label}: the space limit is reached; existing backups were kept.')
    may_be_unknown=getattr(globals()['target'](name),'SPACE_CAN_BE_UNKNOWN',False)
    try:quota=json.loads(rclone('about',remote,'--json',capture=True))
    except RuntimeError:
        if not may_be_unknown:raise
        quota={}
    if quota.get('free') is None and not may_be_unknown:
        raise RuntimeError(f'{label}: the free space could not be checked; existing backups were kept.')
    if quota.get('free') is not None and quota['free']<path.stat().st_size+check.stat().st_size:
        raise RuntimeError(f'{label}: not enough free space; existing backups were kept.')
    staging=remote+'/.melsankel-'+os.urandom(12).hex()+'.partial'
    try:
        rclone('copyto',str(path),staging)
        if remote_digest(staging)!=check.read_text().split()[0]:
            raise RuntimeError(f'{label}: the uploaded backup does not match its checksum.')
        rclone('moveto',staging,target,'--immutable')
        rclone('copyto',str(check),target+'.sha256','--immutable')
    except BaseException:
        try:rclone('deletefile',staging)
        except RuntimeError:pass
        raise


def _retained_names(names,count,keep=None):
    ordered=sorted(names,reverse=True)
    if keep is not None:
        if keep not in ordered:raise RuntimeError('The newly verified backup is missing; retention refused.')
        ordered.remove(keep);ordered.insert(0,keep)
    return set(ordered[:count])


def valid_local_archives(directory=None):
    directory=Path(directory) if directory else local_directory()
    valid=[]
    for path in sorted((p for p in directory.glob('melsankel-*.tar.gz.age') if ARCHIVE_RE.fullmatch(p.name)),reverse=True):
        try:verify_checksum(path)
        except (OSError,RuntimeError):continue
        valid.append(path)
    return valid


# --- the last backup with an application that cannot be copied now ------------------------------------------------------

def _holds():
    """{'last': {service: the newest archive that has it}, 'left': [services that are not in the newest archive]}"""
    try:
        data=json.loads((root()/'_lab'/HOLDS).read_text())
        return {'last':dict(data['last']),'left':list(data['left'])}
    except (OSError,ValueError,KeyError,TypeError):return {'last':{},'left':[]}


def note_holds(archive,has,left):
    """After every archive, before the old ones are cleaned up."""
    last=_holds()['last']
    last={**{slug:last[slug] for slug in left if slug in last},**dict.fromkeys(has,Path(archive).name)}
    atomic_text(root()/'_lab'/HOLDS,json.dumps({'last':last,'left':sorted(left)},indent=2)+'\n',0o644)


def last_with(slug):
    """The newest archive that has a service, or None."""
    return _holds()['last'].get(slug)


def _kept_for_apps():
    data=_holds()
    return {data['last'][slug] for slug in data['left'] if slug in data['last']}


def retain_local(count=None,*,keep=None):
    """Deletes the old copies. Returns the names of those that stay, as retain_remote does."""
    count=count or settings().get('retain',{}).get('local',7)
    valid=valid_local_archives()
    retained=_retained_names([p.name for p in valid],count,Path(keep).name if keep else None)|{p.name for p in valid if p.name in _kept_for_apps()}
    for old in valid:
        if old.name not in retained:
            old.unlink();Path(str(old)+'.sha256').unlink(missing_ok=True)
    return retained


def remote_archives(name):
    """The names of the valid copies on a destination: an archive with a matching checksum file."""
    remote=remote_path(name)
    entries=json.loads(rclone('lsjson',remote,capture=True))
    names={entry['Name'] for entry in entries if not entry.get('IsDir')}
    valid=[]
    for archive in sorted(names,reverse=True):
        if not ARCHIVE_RE.fullmatch(archive) or archive+'.sha256' not in names:continue
        fields=rclone('cat',remote+'/'+archive+'.sha256',capture=True).split()
        if len(fields)==2 and fields[1]==archive and re.fullmatch(r'[a-f0-9]{64}',fields[0]):valid.append(archive)
    return valid


def retain_remote(name,count=None,*,keep=None):
    count=count or settings().get('retain',{}).get(name,30)
    remote=remote_path(name)
    valid=remote_archives(name)
    retained=_retained_names(valid,count,Path(keep).name if keep else None)|(_kept_for_apps()&set(valid))
    for archive in valid:
        if archive in retained:continue
        rclone('deletefile',remote+'/'+archive)
        rclone('deletefile',remote+'/'+archive+'.sha256')
    return retained


def delete_changes(name):
    """The store of the big services on a destination (backup_changes)."""
    import backup_changes
    if not (root()/'_lab'/backup_changes.PASSWORD).exists():return
    place=backup_changes.store(name)
    if not place.exists():return
    if place.local:shutil.rmtree(place.address)
    else:rclone('purge',place.address.removeprefix('rclone:'))


def delete_remote_copies(name,*,keep=None):
    """Delete every copy on a destination, except the one named `keep` (a key rotation or a removal)."""
    remote=remote_path(name)
    for archive in remote_archives(name):
        if archive==keep:continue
        rclone('deletefile',remote+'/'+archive)
        rclone('deletefile',remote+'/'+archive+'.sha256')


def delete_local_copies(*,keep=None):
    for path in valid_local_archives():
        if path.name==keep:continue
        path.unlink();Path(str(path)+'.sha256').unlink(missing_ok=True)


def archive_time(name):
    """When a backup was made, as a person reads it; its name holds the time in UTC."""
    return format_time(dt.datetime.strptime(ARCHIVE_RE.fullmatch(name)[1],'%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc))


def _newest_copy(label,names,whole):
    """(state, detail) for the names of the finished copies, newest first. The newest one counts: a damaged one is never passed over,
    and only then the one before it is read as well."""
    if not names:return 'warning',f'{label}: no valid copy found'
    if whole(names[0]):return 'ok',names[0]
    if len(names)==1:other='there is no other copy'
    else:other='the one before it is '+('whole, ' if whole(names[1]) else 'damaged too, ')+archive_time(names[1])
    return 'critical',f'{label}: {archive_time(names[0])} is damaged; {other}'


def finished_archives(directory=None):
    """The names of the finished local copies, newest first. Without its checksum file a copy is not finished, as on the other destinations."""
    folder=Path(directory) if directory else local_directory()
    return sorted((p.name for p in folder.glob('melsankel-*.tar.gz.age') if ARCHIVE_RE.fullmatch(p.name) and Path(str(p)+'.sha256').is_file()),reverse=True)


def changes_state(name):
    """The same for the big services, whose copies are not in the archive."""
    import backup_changes
    if not (root()/'_lab'/backup_changes.PASSWORD).exists():return 'ok',''
    place=backup_changes.store(name)
    return place.check() if place.exists() else ('ok','')


def check_destinations():
    """The check that needs no key (40.2 point 9): a destination answers and its newest copy matches its checksum.

    Returns {name: (state, detail)} with state ok, warning or critical; `mlsk watch` reports it weekly.
    """
    def local_whole(name):
        try:verify_checksum(local_directory()/name)
        except RuntimeError:return False
        return True
    result={}
    for name in selected():
        label=backup_settings.LABELS[name]
        try:
            if name=='local':
                result[name]=_newest_copy(label,finished_archives(),local_whole)
            else:
                place=remote_path(name)
                result[name]=_newest_copy(label,remote_archives(name),
                                          lambda archive:remote_digest(place+'/'+archive)==rclone('cat',place+'/'+archive+'.sha256',capture=True).split()[0])
            state=changes_state(name)
            if state[0]!='ok' and result[name][0]!='critical':result[name]=state
        except (OSError,ValueError,RuntimeError,json.JSONDecodeError) as error:
            result[name]=('warning',f'{label}: {getattr(error,"short",error)}. To change the connection, run: mlsk backup configure')
    return result


# --- The archive --------------------------------------------------------------------------------

def plan_inventory(root_dir, inspect=True, only=None, place=None, left=None):
    """What a full backup holds, from the registry and Docker: roots, images, applications. Stops and writes nothing.
    `place`: the folder where the archive is made. `left`: {application: why} of those that cannot be copied (backup_plan)."""
    root_dir=Path(root_dir)
    apps=[entry for entry in json.loads((root_dir/'_lab/apps.json').read_text()) if only in (None,entry['slug']) and entry['slug'] not in (left or {})]
    import backup_changes
    big=[] if only else backup_changes.services([entry['slug'] for entry in apps])  # the copy of one service holds all of it
    if big:backup_changes.ensure_password(root_dir/'_lab')
    return backup_inventory.plan(root_dir,apps,configured(),load_config_path(),place or staging_directory(),inspect=inspect,changes=big,left=left)


def load_config_path():
    return _CONTEXT[2] if _CONTEXT and _CONTEXT[2] else config_path()


def local_usage(directory):
    """Count nested incoming/temporary files without following external symbolic links."""
    return sum(path.stat().st_size for path in Path(directory).rglob('*') if not path.is_symlink() and path.is_file())


def host_facts(cfg=None):
    """What a restore compares with the device it runs on (40.6, 42.6 point 3), and what it only mentions: whether SSH was safe."""
    import ssh_access
    cfg=cfg or configured()
    system=cfg['system']
    return {'os_id':str(system.get('os_id','')),'os_version':str(system.get('os_version','')),
            'domain':str(cfg['domain']['name']),'username':str(system['username']),'uid':str(system.get('uid','')),
            'lan_ip':str(cfg['network']['host_ip']),'architecture':str(system.get('architecture','')),'ssh':'safe' if ssh_access.is_on() else ''}


def estimate_size(root_dir=None, place=None):
    """The size of the data to back up, counted before any service is stopped."""
    import backup_plan
    # With Docker: named volumes and resolved paths are known only there.
    return sum(group['size'] for group in backup_plan.make(root_dir or root(),place or staging_directory()).groups)


def archive(root_dir=None,destination=None,inspect=True,recipient_key=None):
    """One full archive for every destination, compressed directly into age (I19: it says what it does).

    Everything at once, for tools and tests. A backup run copies group by group while each is stopped (backup_session).
    """
    import backup_session
    session=backup_session.Session(root_dir,destination,inspect,recipient_key)
    try:
        for group in session.groups:session.write_group(group['name'])
        return session.finish()
    except BaseException:
        session.abort()
        raise


def verify_checksum(path):
    path=Path(path)
    check=Path(str(path)+'.sha256')
    if not check.is_file():
        raise RuntimeError('Backup checksum is missing.')
    fields=check.read_text().split()
    if len(fields)!=2 or fields[1]!=path.name or not re.fullmatch(r'[a-f0-9]{64}',fields[0]):
        raise RuntimeError('Invalid backup checksum file.')
    expected=fields[0]
    with path.open('rb') as file:
        actual=hashlib.file_digest(file,'sha256').hexdigest()
    if expected!=actual:
        raise RuntimeError('Backup checksum does not match.')


def restore(archive_path,destination,key,allow_staging=False):
    """Decrypt and verify an archive into a new folder. It never touches the live data."""
    archive_path=Path(archive_path).resolve();destination=Path(destination).resolve()
    verify_checksum(archive_path)
    if destination.exists() or destination.is_symlink() or destination==root() or (root() in destination.parents and not allow_staging):
        raise RuntimeError('The restore destination must be a new folder outside the melSanKel data folder.')
    backup_archive.extract(archive_path,destination,key)
    return destination


def verify_restored(destination):
    return backup_archive.verify(Path(destination))


def pending():
    """Archives that were made but not yet uploaded to every destination: {destination: archive name}."""
    try:return json.loads(pending_path().read_text())
    except (OSError,ValueError):return {}


def save_pending(values):
    if values:atomic_text(pending_path(),json.dumps(values,indent=2)+'\n',0o644)
    else:pending_path().unlink(missing_ok=True)


@contextlib.contextmanager
def downloaded_latest(name):
    """The newest valid copy of a remote destination, downloaded into the staging folder for a restore test."""
    remote=remote_path(name)
    items=json.loads(rclone('lsjson',remote,capture=True));names={v['Name'] for v in items}
    candidates=sorted((v for v in items if ARCHIVE_RE.fullmatch(v['Name']) and v['Name']+'.sha256' in names),key=lambda v:v['Name'],reverse=True)
    directory=staging_directory()
    with tempfile.TemporaryDirectory(prefix='.melsankel-incoming-',dir=directory) as temp:
        incoming=Path(temp)
        if os.geteuid()==0:
            account=pwd.getpwnam(configured()['system']['username']);os.chown(incoming,account.pw_uid,account.pw_gid)
        for item in candidates:
            required=item['Size']+256*1024**2
            limit=settings().get('limits',{}).get('local',0) if settings().get('local') else 0
            if shutil.disk_usage(directory).free<required or (limit and local_usage(directory)+required>limit):
                raise RuntimeError('Not enough free space for the restore test of '+backup_settings.LABELS[name]+'.')
            path=incoming/item['Name']
            rclone('copyto',remote+'/'+path.name,str(path));rclone('copyto',remote+'/'+path.name+'.sha256',str(path)+'.sha256')
            try:verify_checksum(path)
            except (OSError,RuntimeError):
                path.unlink(missing_ok=True);Path(str(path)+'.sha256').unlink(missing_ok=True)
                continue
            yield path
            return
        raise RuntimeError('No valid backup was found on '+backup_settings.LABELS[name]+'.')


def restore_test(path='latest',source=None):
    """Decrypt a backup into a separate folder and check it (`mlsk backup test`). Needs the key; never automatic."""
    chosen=selected()
    if not chosen:raise RuntimeError('Backups are not set up. Run: mlsk backup configure')
    source=source or chosen[0]
    if source not in chosen:raise RuntimeError(backup_settings.LABELS.get(source,source)+' is not one of your backup destinations.')
    heading('Backup test')
    place='' if source=='local' else ', the one on '+backup_settings.LABELS[source]+','
    print('  '+('The newest backup'+place if path=='latest' else 'This backup')+' is opened with your key in a separate folder and checked.')
    print('  Your data does not change.')
    blank_line()
    with contextlib.ExitStack() as resources:
        if source!='local':
            if path!='latest':raise ValueError('The test of a remote destination uses its newest copy.')
            archive_file=resources.enter_context(downloaded_latest(source))
        else:
            archive_file=latest() if path=='latest' else Path(path)
            newest=finished_archives()[:1] if path=='latest' else []
            if newest and newest[0]!=archive_file.name:
                _status('',f'The newest backup, {archive_time(newest[0])}, is damaged. This tests the newest one that is whole.','warning')
                blank_line()
        key=enter_key()
        blank_line()
        tmp=resources.enter_context(tempfile.TemporaryDirectory(prefix='.melsankel-restore-test-',dir=staging_directory()))
        result=restore(archive_file,Path(tmp)/'restored',key,allow_staging=True)
        if not (result/'_lab/apps.json').is_file():
            raise RuntimeError('The backup does not contain the list of services.')
        made=archive_time(archive_file.name) if ARCHIVE_RE.fullmatch(archive_file.name) else archive_file.name
        _status('',f'The backup of {made} opens with your key and is complete','success')
    atomic_text(root()/'_lab/backup-test.json',json.dumps({'time':time.time(),'source':source,'archive':archive_file.name},indent=2)+'\n',0o644)


def latest():
    items=valid_local_archives()
    if items:return items[0]
    raise RuntimeError('No valid local backup found.')


if __name__=='__main__':
    # `setup` is the installation step; every other action goes through `mlsk backup`.
    command=sys.argv[1] if len(sys.argv)>1 else ''
    try:
        import backup_configure
        if command=='setup':sys.exit(0 if backup_configure.setup() else 3)
        if command=='count':print(len(selected()));sys.exit(0)
        raise ValueError('Use setup or count.')
    except (Paused, KeyboardInterrupt, EOFError):
        paused();sys.exit(3)
    except (ValueError,RuntimeError,subprocess.CalledProcessError,OSError,tarfile.TarError) as exc:
        _error('Backup: '+str(exc))
        sys.exit(1)
