"""Full-data inventory. No Docker stores, recursive backups or name-based cache filtering."""
import base64
import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path
import compose_files
import history
import plugins

SCHEMA = 2
EXCLUDES = {}  # core services need no exclusions yet
CONTROL_FILES = ('apps.json', 'backup-recipient.txt', 'backup-settings.json',
                 'backup-targets.json', 'rclone.conf', 'telegram.json', 'telegram-bot.json', 'watch-settings.json', 'data-mounts.json',
                 # Applications added with the App Manager: the registry, what is wanted running, saved drafts and the journals.
                 'user-apps.json', 'app-intent.json', 'app-drafts', 'app-transactions', 'devices.json', 'people.yaml', 'accounts.json', *history.NAMES, 'restic-password', 'backup-holds.json',
                 *(name for target in plugins.load('backup_targets') for name in getattr(target, 'FILES', ())))
SYSTEM_BINDS = {'/etc/localtime', '/etc/timezone', '/var/run/docker.sock', '/run/docker.sock', '/run/udev'}


def docker(*args):
    result = subprocess.run(['docker', *map(str, args)], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('Docker inventory failed: ' + str(args[0]))
    return json.loads(result.stdout or '[]')


def mount_identity(path):
    """Capture the containing filesystem, including a parent mount of a not-yet-created path."""
    p = Path(path).absolute()
    while not p.exists():
        if p.is_symlink():
            raise RuntimeError('Broken symbolic link in storage path: ' + str(p))
        p = p.parent
    result = subprocess.run(['findmnt', '--json', '--target', str(p), '--output', 'TARGET,SOURCE,FSTYPE,UUID'],
                            capture_output=True, text=True, check=True)
    entries = json.loads(result.stdout).get('filesystems', [])
    if len(entries) != 1:
        raise RuntimeError('Cannot identify filesystem: ' + str(path))
    item = entries[0]
    return {k: item.get(k) or '' for k in ('target', 'source', 'fstype', 'uuid')}


def parent_disk(source):
    """The whole disk behind a device ('/dev/sda2' is on '/dev/sda'); the device itself when that cannot be told."""
    device = str(source).split('[')[0]
    if not device.startswith('/dev/'):
        return device
    try:
        result = subprocess.run(['lsblk', '-no', 'PKNAME', device], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return device
    parent = result.stdout.strip().splitlines()[0].strip() if result.returncode == 0 and result.stdout.strip() else ''
    return '/dev/' + parent if parent else device


def same_disk(first, second, parent=parent_disk):
    """True when two mount identities (see mount_identity) are on the same physical disk (3.8)."""
    a, b = first.get('source', ''), second.get('source', '')
    if not a or not b:
        return False
    return a.split('[')[0] == b.split('[')[0] or parent(a) == parent(b)


def check_mount(path, expected):
    actual = mount_identity(path)
    keys = ('target', 'uuid', 'fstype') if expected.get('uuid') else ('target', 'source', 'fstype')
    if any(actual.get(k) != expected.get(k) for k in keys):
        raise RuntimeError('Expected backup/data disk is not mounted at ' + str(path))


def check_expected_mount(path, actual, previous=None, fstab=Path('/etc/fstab')):
    """Reject an absent configured filesystem instead of adopting its empty mountpoint."""
    path=Path(path).absolute()
    if previous is not None:
        check_mount(path, previous)
    expected=[]
    if fstab.is_file():
        for line in fstab.read_text().splitlines():
            fields=line.split('#',1)[0].split()
            if len(fields)<3:continue
            source,target,kind=(re.sub(r'\\([0-7]{3})',lambda m:chr(int(m.group(1),8)),v) for v in fields[:3])
            location=Path(target)
            if target!='/' and location.is_absolute() and _inside(path,location):
                expected.append((location,source,kind))
    if expected:
        target,source,kind=max(expected,key=lambda item:len(item[0].parts))
        if actual['target']!=str(target) or (kind!='auto' and actual['fstype']!=kind):
            raise RuntimeError('Required data filesystem is not mounted: '+str(target))
        if source.startswith('UUID=') and actual['uuid']!=source[5:]:
            raise RuntimeError('Required data filesystem UUID differs: '+str(target))
    if str(path).startswith(('/mnt/','/media/')) and actual['target']=='/':
        raise RuntimeError('Required data disk is not mounted: '+str(path))


def save_mounts(root, roots, before=None):
    """Seal expected data locations only after the complete inventory succeeds."""
    target=Path(root)/'_lab/data-mounts.json'
    if not target.parent.is_dir():return
    if target.is_symlink():raise RuntimeError('Unsafe data mount registry')
    values={**(before or {}),**{r['source']:r['mount'] for r in roots if r['kind'] not in ('config','control')}}
    raw=json.dumps(values,sort_keys=True,indent=2)+'\n'
    if target.exists() and target.read_text()==raw:return
    fd,name=tempfile.mkstemp(prefix='.data-mounts-',dir=target.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        if os.geteuid()==0:
            owner=target.parent.stat();os.chown(name,owner.st_uid,owner.st_gid)
        os.chmod(name,0o600);os.replace(name,target)
    finally:Path(name).unlink(missing_ok=True)


def same_host(old, new):
    checks = [('system', k) for k in ('username', 'uid', 'gid', 'architecture')]
    checks += [('network', k) for k in ('host_ip', 'interface', 'gateway')]
    checks += [('domain', 'name'), ('paths', 'stacks_dir')]
    differences = []
    for section, key in checks:
        a, b = old.get(section, {}).get(key), new.get(section, {}).get(key)
        if a != b:
            differences.append(f'{section}.{key}: expected {a!r}, current {b!r}')
    if differences:
        raise RuntimeError('Same-device restore settings do not match:\n  ' + '\n  '.join(differences))


def _not_in_backup(slug):
    """What a core service or an extra says about itself, such as the backups of the computers."""
    return next((getattr(module, 'NOT_IN_BACKUP', ()) for module in plugins.load('services') if module.ID == slug), ())


def _inside(path, parent):
    return path == parent or parent in path.parents


class AppProblem(RuntimeError):
    """One service or application cannot be copied. `reason` follows its name."""
    def __init__(self, slug, name, why):
        super().__init__(f'{name} cannot be copied: {why}.')
        self.slug, self.reason = slug, why


SPOKEN = {'Required backup source is missing: ': ' is missing', 'Data changed during backup: ': ' changed while it was copied',
          'Directory changed during backup: ': ' changed while it was copied', 'Uninventoried external symbolic link: ': ' leads to data outside the backup',
          'Uninventoried nested filesystem: ': ' is on another disk', 'Backup link escapes inventoried data': 'it leads to data that is not in the backup'}


def reason(error):
    """What is wrong with one application, in words that follow its name."""
    text = str(error).strip().rstrip('.')
    if text == 'Docker inventory failed: compose':
        return 'its Compose file is broken'
    if 'not mounted' in text or 'UUID differs' in text:
        return 'its disk is not connected'
    if isinstance(error, subprocess.CalledProcessError):
        return 'Docker does not answer'
    if isinstance(error, OSError) and error.strerror:
        return f"{error.filename or 'its data'} cannot be read ({error.strerror})"
    for start, end in SPOKEN.items():
        if text.startswith(start):
            return text.removeprefix(start) + end
    return text


@contextlib.contextmanager
def _of(app):
    """Whatever goes wrong in here belongs to this application."""
    try:
        yield
    except AppProblem:
        raise
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        raise AppProblem(app['slug'], app.get('name') or app['slug'], reason(error)) from error


def plan(root, apps, cfg, config_file, backup_dir, inspect=True, changes=(), left=None):
    """`changes`: services whose folder goes elsewhere (backup_changes); only their settings files are in the archive.
    `left`: {application: why} of those that were taken out of `apps`, because they cannot be copied now."""
    root, backup_dir = Path(root).resolve(), Path(backup_dir).resolve()
    # A saved user application has no project folder yet; prepared and deployed ones are backed up.
    from app_registry import with_project
    import backup_selection
    # A user application can stay out of the backup or leave out some of its folders (backup_selection).
    chosen = backup_selection.selection(with_project(apps, root))
    apps = [entry for entry, _ in chosen]
    left_out = {entry['slug']: paths for entry, paths in chosen}
    roots, external, images = [], {}, {}
    registry=root/'_lab/data-mounts.json'
    if registry.is_symlink():raise RuntimeError('Unsafe data mount registry')
    known=json.loads(registry.read_text()) if registry.exists() else {}
    def add(path, archive, kind='bind', **extra):
        path = Path(os.path.abspath(path))
        if path.is_symlink() or path.resolve()!=path:
            raise RuntimeError('Storage root must not contain symbolic links: ' + str(path))
        if not path.exists():
            raise RuntimeError('Required backup source is missing: ' + str(path))
        if _inside(path, backup_dir) or _inside(backup_dir,path):
            raise RuntimeError('Backup destination overlaps required data: ' + str(path))
        identity = mount_identity(path)
        check_expected_mount(path,identity,known.get(str(path)))
        if any(_inside(path, Path(r['source'])) and identity==r['mount'] for r in roots):
            return
        roots.append({'source': str(path), 'archive': archive, 'kind': kind, 'mount': identity, **extra})

    def claim(path, identity, slug):
        """True when a root covers the path; that root then also belongs to this application (it decides who is stopped with it)."""
        for r in roots:
            if _inside(path, Path(r['source'])) and identity == r['mount']:
                if r.get('app') != slug and slug not in r.setdefault('users', []):
                    r['users'].append(slug)
                return True
        return False

    for app in apps:
        slug = app['slug']
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', slug):
            raise RuntimeError('Unsafe application slug')
        folder = root / slug
        with _of(app):
            if not folder.exists():
                raise AppProblem(slug, app.get('name') or slug, 'its folder is missing')
            add(folder, slug, app=slug, exclude=[*EXCLUDES.get(slug, ()), *left_out[slug],
                                                 *(sorted(p.name for p in folder.iterdir() if p.is_dir() and not p.is_symlink()) if slug in changes else ())])
    for name in CONTROL_FILES:
        p = root / '_lab' / name
        if p.exists():
            add(p, '_lab/' + name, 'control')
    add(config_file, 'melsankel/config.toml', 'config')

    for app in apps:
        with _of(app):
            folder, slug = root / app['slug'], app['slug']
            import app_registry
            # A user application is its own Compose project with the managed layer; the core services are not.
            user = app_registry.is_user_app(app)
            base = (['--project-name', app_registry.project_name(slug)] if user else []) + compose_files.arguments(folder, include_managed=user)
            if inspect:
                model = docker('compose', *base, '--profile', '*', 'config', '--no-env-resolution', '--format', 'json')
                ids = subprocess.run(['docker', 'compose', *base, '--profile', '*', 'ps', '-aq'],
                                     check=True, capture_output=True, text=True).stdout.split()
                containers = docker('inspect', *ids) if ids else []
            else:
                import yaml
                model = yaml.safe_load((folder / 'compose.yaml').read_text())
                containers = []
            references=[]
            for service in model.get('services',{}).values():
                for entry in service.get('env_file',[]):
                    path=entry.get('path') if isinstance(entry,dict) else entry
                    if not path:continue
                    p=Path(path);p=p if p.is_absolute() else folder/p
                    if not p.exists() and isinstance(entry,dict) and not entry.get('required',True):continue
                    references.append(p)
            for family in ('configs','secrets'):
                for entry in model.get(family,{}).values():
                    if entry.get('external'):raise RuntimeError('External Compose '+family+' need explicit backup support')
                    if entry.get('file'):
                        p=Path(entry['file']);references.append(p if p.is_absolute() else folder/p)
            for p in references:
                p=Path(os.path.abspath(p))
                if p==root or p in root.parents or any(_inside(p,Path(v)) for v in ('/proc','/sys','/dev','/run','/etc','/usr','/bin','/sbin','/lib','/var/lib/docker','/var/lib/containerd')):
                    raise RuntimeError('Unsafe configuration file source')
                if claim(p,mount_identity(p),slug):continue
                add(p,'_external/'+hashlib.sha256(str(p).encode()).hexdigest()[:24],bindings=[])
                claim(p,mount_identity(p),slug)
            runtime = {}
            for container in containers:
                labels = container.get('Config', {}).get('Labels') or {}
                if labels.get('io.melsankel.app') != slug:
                    raise RuntimeError('A container that does not belong to melSanKel was found in the service: ' + slug)
                service_name = labels.get('com.docker.compose.service')
                runtime.setdefault(service_name, []).append(container)
            unknown=set(runtime)-set(model.get('services',{}))
            if unknown:
                raise RuntimeError('Runtime services are absent from Compose; reconcile them before full backup: '+', '.join(sorted(map(str,unknown))))
            for service_name, service in model.get('services', {}).items():
                if inspect:
                    image = service.get('image', '')
                    refs = []
                    for container in runtime.get(service_name, []):
                        info = docker('image', 'inspect', container['Image'])[0]
                        digests = info.get('RepoDigests') or []
                        image_base=image.split('@')[0]
                        repository=image_base.rsplit(':',1)[0] if ':' in image_base.rsplit('/',1)[-1] else image_base
                        match = next((v for v in digests if v.split('@')[0] == repository), None)
                        if not match and user:
                            continue  # Built on this device: the restore builds it again or names the application that cannot start.
                        if not match:
                            raise RuntimeError('No downloadable image digest for ' + slug + '/' + service_name)
                        refs.append(match)
                    if refs and len(set(refs)) != 1:
                        raise RuntimeError('Different images in service replicas: ' + slug + '/' + service_name)
                    if refs or '@sha256:' in image:
                        images[slug + '/' + service_name] = refs[0] if refs else image
                    elif not user:
                        raise RuntimeError('Pin an immutable image digest before full backup: '+slug+'/'+service_name)
                    # else: an application of the owner without a container; the restore uses the name in its Compose file.
                mounts = list(service.get('volumes', []))
                for container in runtime.get(service_name, []):
                    for m in container.get('Mounts', []):
                        declared=next((v for v in mounts if isinstance(v,dict) and v.get('target')==m['Destination']),{})
                        options=dict(declared.get('volume',{}))
                        host=next((v for v in container.get('HostConfig',{}).get('Mounts',[]) if v.get('Target')==m['Destination']),{})
                        runtime_options=host.get('VolumeOptions',{})
                        if 'NoCopy' in runtime_options:options['nocopy']=runtime_options['NoCopy']
                        if 'Subpath' in runtime_options:options['subpath']=runtime_options['Subpath']
                        mounts.append({'type':m['Type'],'source':m.get('Name') if m['Type']=='volume' else m.get('Source'),
                                       'target':m['Destination'],'read_only':not m.get('RW',not declared.get('read_only',False)),
                                       'volume':options})
                outside = _not_in_backup(slug)
                for m in mounts:
                    if isinstance(m, str):
                        parts = m.split(':')
                        source = parts[0] if len(parts) > 1 else None
                        m = {'type': 'bind' if source and (source.startswith('/') or source.startswith('.')) else 'volume',
                             'source': source, 'target': parts[1] if len(parts) > 1 else parts[0]}
                    kind, source, target = m.get('type', 'volume'), m.get('source'), m.get('target')
                    if kind == 'tmpfs' or target in outside:
                        continue
                    if kind == 'volume':
                        if not source:
                            if runtime.get(service_name):
                                # An inspect entry below identifies this anonymous volume.
                                continue
                            continue  # No container ever created: no anonymous data exists yet.
                        declarations = model.get('volumes', {})
                        declaration=declarations.get(source) or {}
                        source = declaration.get('name', source)
                        if not inspect:
                            raise RuntimeError('Volume inventory requires Docker')
                        listed=subprocess.run(['docker','volume','ls','-q'],check=True,capture_output=True,text=True).stdout.split()
                        if source not in listed:
                            if not runtime.get(service_name) and not declaration.get('external'):
                                continue  # An uncreated internal volume has no data to restore.
                            raise RuntimeError('Expected persistent Docker volume is missing: '+source)
                        volume = docker('volume', 'inspect', source)[0]
                        if volume.get('Driver') != 'local' or volume.get('Options'):
                            raise RuntimeError('Volume needs explicit filesystem handling: ' + source)
                        key = 'volume:' + source
                        if key not in external:
                            archive = '_volumes/' + hashlib.sha256(source.encode()).hexdigest()[:24]
                            external[key] = archive
                            add(volume['Mountpoint'], archive, 'volume', volume=source, bindings=[])
                        entry = next(r for r in roots if r['archive'] == external[key])
                        binding = {'app': slug, 'service': service_name, 'target': target,
                                   'read_only':bool(m.get('read_only',False)),'volume':m.get('volume',{})}
                        entry['bindings']=[b for b in entry['bindings'] if (b['app'],b['service'],b['target'])!=(slug,service_name,target)]
                        entry['bindings'].append(binding)
                        continue
                    if kind != 'bind' or not source:
                        raise RuntimeError('Unknown persistent mount in ' + slug)
                    p = Path(source)
                    p = p if p.is_absolute() else folder / p
                    p = Path(os.path.abspath(p))
                    if str(p) in SYSTEM_BINDS or str(p).startswith(('/dev/', '/run/udev/')):
                        continue
                    if slug in ('kopia','backrest') and target=='/destination':
                        external['backup:'+str(p)]=str(p)
                        continue
                    if p == root or p == root / '_backups' or _inside(p, backup_dir):
                        continue  # Managers' whole-stack view and recursive backup destinations.
                    identity=mount_identity(p)
                    if claim(p, identity, slug):
                        continue
                    if p in root.parents or any(_inside(p, Path(s)) for s in ('/proc', '/sys', '/dev', '/run', '/etc', '/usr', '/bin', '/sbin', '/lib', '/var/lib/docker', '/var/lib/containerd')):
                        raise RuntimeError('Unclassified system bind mount: ' + str(p))
                    key = str(p)
                    if key not in external:
                        external[key] = '_external/' + hashlib.sha256(key.encode()).hexdigest()[:24]
                        add(p, external[key], bindings=[])
                    entry = next(r for r in roots if r['archive'] == external[key])
                    binding = {'app': slug, 'service': service_name, 'target': target}
                    if binding not in entry['bindings']:
                        entry['bindings'].append(binding)
    # The disk of an application that is not here stays known, so that its empty folder is never taken for the data.
    save_mounts(root,roots,known if left else {})
    if registry.exists() and not any(r['source']==str(registry) for r in roots):
        add(registry,'_lab/data-mounts.json','control')
    return {'version': SCHEMA, **({'left_out': dict(left)} if left else {}), **({'changes': [a['slug'] for a in apps if a['slug'] in changes]} if changes else {}), 'roots': roots, 'images': images, 'apps': [a['slug'] for a in apps], 'stacks_dir': str(root), 'backup_excludes':[v for k,v in external.items() if k.startswith('backup:')]}


def entries(plan, backup_dir, only=None):
    """Yield explicit files, directories and safe links, never silently omit data.

    `only` is a set of root archive names: just those roots are walked (one part of the backup). Safe links are
    still checked against every root of the plan.
    """
    roots = plan['roots']
    excluded_backups = [Path(backup_dir).resolve(),*[Path(v).resolve() for v in plan.get('backup_excludes',[])]]
    seen = set()
    for item in roots:
        if only is not None and item['archive'] not in only:
            continue
        base = Path(item['source'])
        check_mount(base, item['mount'])
        excludes = [base / p for p in item.get('exclude', [])]
        def visit(path, relative):
            if path in seen:
                return
            if any(_inside(path.absolute(),p) for p in excluded_backups) or any(_inside(path,p) for p in excludes):
                return
            st = path.lstat()
            name = item['archive'] + ('/' + relative.as_posix() if relative.parts else '')
            if stat.S_ISLNK(st.st_mode):
                resolved = path.resolve(strict=True)
                if not any(_inside(resolved, Path(r['source']).resolve()) for r in roots):
                    raise RuntimeError('Uninventoried external symbolic link: ' + str(path))
                seen.add(path)
                yield name, path
            elif stat.S_ISDIR(st.st_mode):
                if path!=base and any(path==Path(r['source']) for r in roots):return
                if st.st_dev != base.stat().st_dev:
                    raise RuntimeError('Uninventoried nested filesystem: ' + str(path))
                seen.add(path)
                yield name, path
                for child in sorted(path.iterdir()):
                    yield from visit(child, relative / child.name)
            elif stat.S_ISREG(st.st_mode):
                seen.add(path)
                yield name, path
            elif not stat.S_ISSOCK(st.st_mode):
                raise RuntimeError('Unsupported special data file: ' + str(path))
        yield from visit(base, Path())


def metadata(path):
    st = path.lstat()
    attrs = {}
    if not path.is_symlink():
        for name in os.listxattr(path):
            attrs[name] = base64.b64encode(os.getxattr(path, name)).decode()
    result = {'uid': st.st_uid, 'gid': st.st_gid, 'mode': stat.S_IMODE(st.st_mode),
              'mtime_ns': st.st_mtime_ns, 'xattrs': attrs}
    if path.is_symlink():
        result.update(type='link', target=os.readlink(path))
    elif path.is_dir():
        result.update(type='directory')
    else:
        with path.open('rb') as stream:
            result.update(type='file', size=st.st_size, sha256=hashlib.file_digest(stream, 'sha256').hexdigest())
    return result
