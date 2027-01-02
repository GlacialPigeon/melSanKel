"""mlsk watch."""
import json, os, subprocess, time
from terminal_format import Progress, check_rows, columns, format_time, heading as _heading, status as _status
from terminal_format import output as print
import catalogue
from catalogue import read_env
import backup_manager
import boot
import changes_report
import checks_wait
import history_versions
import notifications
import wud_selfupdate
import watch
import kuma_api
import wud_api
import cli.registry as registry
import cli.base as base
import cli.kuma as kuma
import cli.proxy as proxy
import cli.services as services
import cli.vault as vault

class WatchHost(watch.Host):
    """The device as `mlsk watch` sees it, with the pieces that need Docker and Uptime Kuma."""

    MONITOR='watch.json'
    MONITOR_SECONDS=20*60  # the timer runs every five minutes: four missed runs turn the push monitor down

    def __init__(self):
        super().__init__(base.ROOT,notifications.channel())

    def server_ip(self):
        return catalogue.HOST

    def address_reserved(self):
        from setup_config import load
        try:return load()['network'].get('stable_ip')=='router'
        except (OSError,ValueError,KeyError):return False  # the warning is what matters, not its last line

    def domain(self):
        return catalogue.DOMAIN

    def uses(self, way):
        return way in [chosen.ID for chosen in catalogue.ACCESS]

    def public_address(self):
        import domain_address
        return catalogue.HOST in (domain_address.public(catalogue.DOMAIN) or ())

    def served_certificate_days(self):
        import selftest
        try:return selftest.certificate_days(catalogue.HOST,'vault.'+catalogue.DOMAIN)
        except (OSError,KeyError,ValueError):return None

    def updates_pending(self):
        values=read_env(base.ROOT/'wud/.env')
        address=notifications.container_address('mlsk-wud',wud_api.PORT)
        if not address:return None
        try:
            return len(wud_api.rows(wud_api.fetch(address,values.get('WUD_AUTH_ADMIN_USER',''),values.get('WUD_AUTH_ADMIN_PASSWORD',''))))
        except wud_api.WudError:return None

    def _wud_login(self):
        values=read_env(base.ROOT/'wud/.env')
        return notifications.container_address('mlsk-wud',wud_api.PORT),values.get('WUD_AUTH_ADMIN_USER',''),values.get('WUD_AUTH_ADMIN_PASSWORD','')

    def wud_version(self):
        try:
            address,user,password=self._wud_login()
            return wud_api.app_version(address,user,password) if address else None
        except OSError:return None

    def wud_helper(self):
        result=subprocess.run(['docker','ps','-a','--filter','name=^'+wud_selfupdate.HELPER+'$','--format','{{.ID}} {{.State}}'],
                              capture_output=True,text=True,timeout=20)
        line=result.stdout.strip().splitlines()[0].split() if result.returncode==0 and result.stdout.strip() else None
        return (line[0],line[1]=='running') if line and len(line)>=2 else None

    def monitor_path(self):
        return base.ROOT/'autokuma/monitors'/self.MONITOR

    def token(self):
        """The push token: kept as long as the monitor file exists, so the address never changes."""
        try:
            value=json.loads(self.monitor_path().read_text()).get('push_token','')
            if len(value)==32 and value.isalnum():return value
        except (OSError,ValueError):pass
        import secrets,string
        return ''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(32))

    def ensure_monitor(self):
        """The AutoKuma file of the push monitor for this timer (33.4 heartbeat). Nothing happens without AutoKuma."""
        path=self.monitor_path()
        if not path.parent.is_dir() or path.exists():return
        monitor=kuma_api.push_monitor(self.token(),self.MONITOR_SECONDS,'Host checks (mlsk watch)',
                                      'melSanKel: the host checks report here every five minutes. Down means the timer is silent.')
        backup_manager.atomic_text(path,json.dumps(monitor,indent=2)+'\n',0o644)
        if os.geteuid()==0:
            owner=path.parent.stat();os.chown(path,owner.st_uid,owner.st_gid)

    def heartbeat(self):
        if not services.is_running('uptime-kuma'):return
        try:kuma._kuma_push(self.token(),'OK')
        except (OSError,subprocess.CalledProcessError,subprocess.TimeoutExpired):pass  # the next run tries again

FIGURES={'disk-system':'Disk','disk-data':'Data disk','disk-backup':'Backup disk','temperature':'Temperature','memory':'Memory','backup':'Backup','certificate':'Certificate'}

# `mlsk watch --all`: the checks by subject, by the group of the reading. A check that is not here stands under `Other`.
SUBJECTS=(('Hardware',('disk','disk-soon','inodes','temperature','memory','power','heat','io','smart')),
          ('System',('units','restarts','time','reboot','sleep')),
          ('Network',('address','certificate','tailscale','tailscale-key','split-dns')),
          ('Backups',('backup','backup-copy','backup-test')),
          ('Services',('ntfy','mail','scans','computers','computers-space','people','signups','vault-logins','release','wud','apps')))
NAMES={**FIGURES,'inodes-system':'Inodes','inodes-data':'Inodes of the data disk','inodes-backup':'Inodes of the backup disk','backup':'Last backup','backup-copy':'Copies','ntfy':'ntfy',
       'release':'melSanKel','wud-update':"What's Up Docker"}

def _by_subject(readings):
    order=[group for _,groups in SUBJECTS for group in groups]
    return sorted(readings,key=lambda r:order.index(r.group) if r.group in order else len(order))

def answers(readings):
    """[(name, state, text)] for the bot: a check that is fine with the same short values as in `mlsk watch --all`."""
    return [(NAMES.get(r.key,r.label),r.state,r.figure or ', '.join(r.lines) or r.detail) if r.state=='ok' else (r.label,r.state,r.text)
            for r in _by_subject(readings) if r.state!='skipped']

def _every_check(readings,when):
    good=_by_subject(r for r in readings if r.state=='ok')
    row=lambda r:(r.state=='ok',NAMES.get(r.key,r.label),r.lines or (r.figure or r.detail,))
    subject=lambda r:next((title for title,groups in SUBJECTS if r.group in groups),'Other')
    sections=[(title,[row(r) for r in good if subject(r)==title]) for title in (*(title for title,_ in SUBJECTS),'Other')]
    skipped=[row(r) for r in readings if r.state=='skipped']
    sections=[(title,rows) for title,rows in (*sections,('Not checked',skipped)) if rows]
    width=check_rows(sections)
    print()
    columns([('Last run'.ljust(width),when)])

def watch_show(everything=False):
    """`mlsk watch`: the checks now, shown. Nothing is sent and nothing is saved. What needs a look comes first, then the
    measured values; the rest is one line. `everything`: every check with its answer."""
    host=WatchHost()
    with Progress('Checking the server') as progress:
        readings,state=watch.snapshot(host)
        progress.clear()
    _heading('HOST CHECKS')
    last=state.get('last_run')
    wrong=[r for r in readings if r.state in ('warning','critical')]
    needs=f'{"1 check needs" if len(wrong)==1 else str(len(wrong))+" checks need"} a look.'
    first=wrong+[r for r in readings if r.state=='info']
    for r in first:
        _status('',f'{r.label}: {r.text}',{'critical':'error','warning':'warning','info':'info'}[r.state])
    today=time.strftime('%Y-%m-%d')
    when=format_time(last).removeprefix(today).strip()+', repeats every 5 minutes' if last else 'none yet, it repeats every 5 minutes'
    if everything:
        _every_check(readings,when)
        if wrong:print();print('  '+needs)
        return
    if first:print()
    figures=[(FIGURES[r.key],r.figure) for r in readings if r.key in FIGURES and r.figure]
    if figures:
        columns(figures);print()
    skipped=[r.label for r in readings if r.state=='skipped']
    if wrong:print('  '+needs)
    _status('','All other checks are fine' if first else 'All checks are fine','success')
    print()
    label=lambda index:'Not checked' if not index else ' '
    columns([*((label(index),name) for index,name in enumerate(skipped)),('Last run',when),('Details','mlsk watch --all')])

def start_again():
    boot.again(boot.SystemHost(base.ROOT))

def watch_run():
    """One run of the timer (every five minutes, as root). Quiet and successful while a backup holds the lock (R10)."""
    base.require_root()
    import events,log_rotation
    log_rotation.rotate_all(base.ROOT,events.clone_root())
    try:
        with backup_manager.operation_lock(checks=True):
            host=WatchHost()
            # The safety net of the sign-up window (11.4) is inside the lock, because it restarts Vaultwarden. None of these may keep the
            # others or the checks from running.
            for work in (start_again,host.ensure_monitor,proxy.renew_certificate,vault.vault_signups_expire,vault.vault_admin_expire):
                try:work()
                except Exception as error:base._operations_log(f'{work.__name__}: {type(error).__name__}: {error}')
            watch.run(host)
            history_versions.look_quietly(base.ROOT)
            try:changes_report.refresh(base.load_setup())
            except Exception as error:base._operations_log(f'changes: {type(error).__name__}: {error}')
    except RuntimeError as error:
        if str(error).startswith('Another melSanKel maintenance operation'):
            print('  Skipped: a backup or another maintenance operation is running.')
            checks_wait.note()
            try:WatchHost().heartbeat()  # the timer is alive, so its monitor does not turn down during a long backup
            except (OSError,subprocess.SubprocessError):pass  # Uptime Kuma stands still at this moment
            return
        raise

def _setup_watch(q):
    q.add_argument('--all', action='store_true')

@registry.command('watch', setup=_setup_watch, rows=[('NOTIFICATIONS AND CHECKS', 450, 'mlsk watch [--all]', 'Run the checks of the server now: disk, temperature, memory, backup, certificate and more (--all: every check with its answer)')])
def _run_watch(a):
    watch_show(a.all)

@registry.command('watch-run', internal=True)
def _run_watch_run(a):
    import cli.ssh as ssh
    ssh.after_a_start()
    watch_run()

@registry.command('boot-run', internal=True)
def _boot_run(a):
    """Run by melsankel-boot.service after every start of the device (7.5)."""
    import cli.ssh as ssh
    base.require_root()
    ssh.after_a_start()
    boot.run(boot.SystemHost(base.ROOT))

@registry.command('boot-stop', internal=True)
def _boot_stop(a):
    """Run by melsankel-boot.service when the device goes down: marks a clean stop and announces a restart or a shutdown."""
    base.require_root()
    boot.stop(boot.SystemHost(base.ROOT))
