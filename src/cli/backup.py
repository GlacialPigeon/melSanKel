"""mlsk backup: the host side of backup and restore."""
import contextlib, json, subprocess, sys, time
from terminal_format import color, columns, heading as _heading, status as _status, symbol
from terminal_format import output as print
import app_registry
import interaction
import backup_settings
import catalogue
from catalogue import read_env
import backup_manager
import notifications
import kuma_api
import cli.registry as registry
import cli.base as base
import cli.kuma as kuma
import cli.services as services
import plugins

BACKUP_PRIORITY=[m.ID for m in sorted(plugins.load('services'),key=lambda m:getattr(m,'RESTART_ORDER',100))]

def _together(slugs,title):
    """One list for several services; a single one says for itself what happens."""
    return base.service_list(title) if len(slugs)>1 else contextlib.nullcontext()

def _restart_backup_services(running,clear=True):
    known=app_registry.names(base.ROOT)
    ordered=sorted(running,key=lambda slug:BACKUP_PRIORITY.index(slug) if slug in BACKUP_PRIORITY else len(BACKUP_PRIORITY))
    failures=[]
    with _together(ordered,'Starting services'):
        for slug in ordered:
            try:
                # Start the existing containers; backup recovery must not deploy pending edits.
                base.compose(slug,'--profile','*','start','--wait','--wait-timeout','180',*running[slug])
                result=base.compose(slug,'--profile','*','ps','--status','running','--services',capture_output=True,text=True)
                if not set(running[slug]).issubset(set(result.stdout.split())):
                    raise RuntimeError('Services did not restart')
            except (OSError,RuntimeError,subprocess.CalledProcessError):
                failures.append(slug)
                _status('',known.get(slug,slug)+' did not start. Look at: mlsk logs '+slug,'error')
    if clear and not failures:(base.ROOT/'_lab/backup-resume.json').unlink(missing_ok=True)
    return failures

class BackupHost:
    """What a backup, a restore and a key change need from Docker and Uptime Kuma (see backup_run)."""

    def running(self):
        found={}
        for item in app_registry.with_project(base.apps(),base.ROOT):
            try:said=base.compose(item['slug'],'--profile','*','ps','--status','running','--services',capture_output=True,text=True).stdout
            except subprocess.CalledProcessError:said=self._containers(item['slug'],'{{.Label "com.docker.compose.service"}}')
            if said.strip():found[item['slug']]=said.split()
        return found

    def _containers(self,slug,what='{{.ID}}'):
        """What runs of a service, without its Compose file: that of one application can be broken, and the others must not wait for it."""
        return base.run(['docker','ps','--filter','status=running','--filter','label=com.docker.compose.project='+app_registry.project_name(slug),
                         '--filter','label=com.docker.compose.oneoff=False','--format',what],capture_output=True,text=True).stdout

    def stop(self,slugs):
        with _together(slugs,'Stopping services'):
            for slug in slugs:
                try:base.compose(slug,'--profile','*','stop','--timeout','60')
                except RuntimeError:
                    left=self._containers(slug).split()
                    if left:base.run(['docker','stop','-t','60',*left],capture_output=True,text=True)

    def restart(self,running,clear=True):return _restart_backup_services(running,clear)

    def up(self,slugs):
        base.network()
        ordered=sorted(slugs,key=lambda slug:BACKUP_PRIORITY.index(slug) if slug in BACKUP_PRIORITY else len(BACKUP_PRIORITY))
        # The first start on a new device can take minutes: Nginx Proxy Manager installs its certificate plugin again.
        with _together(ordered,'Starting services'):
            for slug in ordered:
                service=next((module for module in plugins.load('services') if module.ID==slug),None)
                # A new device does not have everything yet, for example the folder for the backups of the computers.
                if hasattr(service,'before_start'):service.before_start()
                base.compose(slug,'up','-d','--wait','--wait-timeout','600','--pull','never')

    def create(self,slug):
        """The containers and volumes of an application, without starting it."""
        base.compose(slug,'create','--pull','never',capture_output=True,text=True)

    def platform(self):return catalogue.PLATFORM

    def healthy(self,slugs):
        """Every container of these services runs and none is unhealthy."""
        for slug in slugs:
            listed=base.compose(slug,'ps','-a','--format','json',capture_output=True,text=True).stdout.strip()
            rows=json.loads(listed) if listed.startswith('[') else [json.loads(line) for line in listed.splitlines()]
            if not rows or any(row.get('State')!='running' or row.get('Health')=='unhealthy' for row in rows):return False
        return True

    def telegram_bot(self):
        """Start the bot when the restored settings have it on: its service is not part of a backup. True when it was started."""
        import cli.telegram as telegram
        return telegram.telegram_bot_resume()

    def names(self):
        """The records at the provider of the domain can be gone since the backup. True when they were checked and are right (127)."""
        import cli.proxy as proxy
        return proxy.follow_names(force=True)

    def _kuma_login(self):
        values=read_env(base.ROOT/'autokuma/.env')
        return values.get('AUTOKUMA__KUMA__USERNAME',''),values.get('AUTOKUMA__KUMA__PASSWORD','')

    def maintenance(self,start):
        """A maintenance window mutes the monitors while the services are stopped on purpose (20.1)."""
        username,password=self._kuma_login()
        if not (username and password) or (start and not services.is_running('uptime-kuma')):return
        operation=kuma_api.maintenance_start if start else kuma_api.maintenance_end
        tries=1 if start else 6
        for attempt in range(tries):
            try:
                operation(kuma._kuma_runner,username,password)
                return
            except kuma_api.KumaError:
                if attempt+1<tries:time.sleep(5)
        if start:print('  Note: the Uptime Kuma maintenance window could not be started. Alerts may fire during the backup.')
        else:print('  Note: the Uptime Kuma maintenance window could not be ended. End it in Uptime Kuma under Maintenance.')

    def push(self,message):
        import backup_timer
        kuma._kuma_push(backup_timer.token(),message)

    def notify(self,level,title,body):
        return notifications.notify(level,title,body,strict=False)

    def sleep(self,seconds):time.sleep(seconds)

@backup_manager.operation_lock()
def backup_recover():
    base.require_root()
    pending=base.ROOT/'_lab/backup-resume.json'
    if not pending.exists():return
    failures=_restart_backup_services(json.loads(pending.read_text()))
    if failures:raise RuntimeError('Backup recovery could not restart: '+app_registry.spoken(failures,app_registry.names(base.ROOT)))
    BackupHost().maintenance(False)
    _status('  ✓', 'Services recovered after an interrupted backup', 'success')

@backup_manager.operation_lock()
def backup_now(name=None):
    """One full cold backup (mlsk backup now), or the copy of one service (mlsk backup now NAME)."""
    base.require_root()
    if name:
        import backup_service
        entry=base.app(name)
        backup_service.backup(BackupHost(),name,entry['name']);return
    import backup_run
    backup_run.run(BackupHost(),reason='manual' if sys.stdin.isatty() else 'scheduled')

@backup_manager.operation_lock()
def backup_restore_command(archive):
    base.require_root()
    import backup_restore,backup_service
    from pathlib import Path
    given=Path(archive).expanduser().absolute() if archive else None
    if given and not given.is_file():raise RuntimeError('There is no file '+str(given))
    alone=bool(given and backup_service.NAME_RE.fullmatch(given.name))
    if not alone:
        print('  What do you want to restore?\n\n  [1] Everything\n  [2] One service\n')
        alone=interaction.choice()=='2'
        print()
    if alone:
        backup_service.restore(BackupHost(),given);return
    if not archive:
        found=backup_restore.default_archive()
        if not found:raise RuntimeError('Give the backup file: sudo mlsk backup restore PATH')
        archive=str(found)
    backup_restore.restore(BackupHost(),archive)

@backup_manager.operation_lock()
def backup_undo():
    base.require_root()
    import backup_service
    backup_service.undo(BackupHost())

@backup_manager.operation_lock()
def backup_rotate_key():
    base.require_root()
    import backup_configure,backup_restore
    backup_restore.rotate_key(BackupHost(),create_key=lambda:backup_configure.create(rotating=True))

def backup_verify_now():
    """Read the newest copy of every destination back and compare it with its checksum (6.5). No key is needed."""
    import backup_verify
    with base.no_line('Reading the copies back'):record=backup_verify.run(base.ROOT,time.time())
    if record['results']:_heading('Backup check')
    width=max((len(backup_settings.LABELS.get(name,name)) for name in record['results']),default=0)
    rows=[]
    for name,(state,detail) in sorted(record['results'].items()):
        label=backup_settings.LABELS.get(name,name);kind='success' if state=='ok' else 'error'
        first,*more=[backup_manager.archive_time(detail)+', read back and whole'] if state=='ok' else detail.removeprefix(label+': ').split('; ')
        rows.append((color(symbol(kind),'green' if state=='ok' else 'red')+' '+label.ljust(width),first))
        rows+=[(' '*(len(symbol(kind))+1+width),text) for text in more]
    columns(rows)
    if not record['results']:print('  Backups are not set up. Run: mlsk backup configure')
    return all(state=='ok' for state,_ in record['results'].values())

@registry.command('restore-install', internal=True)
def _run_restore_install(a):
    """The data part of `bash install.sh restore`: the backup is unpacked and confirmed, the services are prepared and stopped."""
    base.require_root()
    import backup_restore,history,restore_install
    with backup_manager.operation_lock():
        manifest,content=restore_install.content()
        backup_restore.replace(BackupHost(),manifest,content,backup_manager.root(),restore_install.saved_name(),time.strftime('%Y%m%dT%H%M%S'),new_device=True,beside=restore_install.place())
        history.restored(backup_manager.root(),manifest['created'])

@registry.command('backup-verify', internal=True)
def _run_backup_verify(a):
    base.require_root()
    backup_verify_now()

@registry.command('backup-recover', internal=True)
def _run_backup_recover(a):
    backup_recover()

def _setup_backup(q):
    q.add_argument('action', choices=['now', 'configure', 'targets', 'test', 'verify', 'restore', 'undo', 'rotate-key', 'timer'])
    q.add_argument('archive', nargs='?')
    q.add_argument('--source', choices=list(backup_settings.TARGETS))

@registry.command('backup',also=('backups','restore','save'),setup=_setup_backup, rows=[('BACKUP AND MAINTENANCE', 500, 'sudo mlsk backup now', 'Create an encrypted full backup now. All services stop for a few minutes'), ('BACKUP AND MAINTENANCE', 505, 'sudo mlsk backup now SERVICE', 'Copy only one service, for example before an update. The others keep running'), ('BACKUP AND MAINTENANCE', 510, 'mlsk backup configure', 'Change destinations, schedule, retention and limits'), ('BACKUP AND MAINTENANCE', 520, 'mlsk backup targets', 'Add, test or remove a backup destination'), ('BACKUP AND MAINTENANCE', 530, 'sudo mlsk backup test [--source ' + '|'.join(backup_settings.TARGETS) + ']', 'Decrypt the newest backup into a separate folder and check it'), ('BACKUP AND MAINTENANCE', 535, 'sudo mlsk backup verify', 'Read the newest copy of every destination back and compare it with its checksum (runs by itself every 7 days). A restore test with your key: sudo mlsk backup test'), ('BACKUP AND MAINTENANCE', 540, 'sudo mlsk backup restore [FILE]', 'Restore everything or one service from a backup. Everything needs the same system, domain, user and IP; the backup and check timers are set up again'), ('BACKUP AND MAINTENANCE', 545, 'sudo mlsk backup undo', 'Bring back what a service was before its last restore, until the next full backup'), ('BACKUP AND MAINTENANCE', 550, 'sudo mlsk backup rotate-key', 'Change the recovery key; the old backups are deleted after the new one is checked everywhere')])
def _run_backup(a):
    import backup_configure
    if a.action=='configure':backup_configure.configure()
    elif a.action=='targets':backup_configure.targets()
    elif a.action=='now':backup_now(a.archive)
    elif a.action=='test':
        base.require_root();backup_manager.restore_test(a.archive or 'latest',a.source)
    elif a.action=='verify':
        base.require_root()
        if not backup_verify_now():raise SystemExit(1)
    elif a.action=='restore':backup_restore_command(a.archive)
    elif a.action=='undo':backup_undo()
    elif a.action=='rotate-key':backup_rotate_key()
    elif a.action=='timer':
        base.require_root()
        import backup_timer
        backup_timer.write_monitor(backup_manager.settings())
        _status('  ✓','The backup schedule is applied' if backup_timer.apply() else 'Backups are not set up, so no schedule runs','success')
