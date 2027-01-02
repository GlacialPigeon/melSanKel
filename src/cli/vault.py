"""Vaultwarden: sign-ups and the admin page."""
import contextlib, fcntl, os, pwd, subprocess, time
from terminal_format import after_ctrl_c, blank_line, heading as _heading, literal, status as _status, web_address
from terminal_format import output as print, command_block as _commands
import compose_files
from catalogue import read_env
import interaction
from interaction import ask
from setup_config import load as load_setup
from vault_sync import save_later as vault_save_later, sign_in as vault_sign_in, sync as vault_sync
import backup_manager
import history
import notifications
import vault_admin
import vault_push
import cli.registry as registry
import cli.base as base
import cli.services as services

READY_MINUTES=3

@contextlib.contextmanager
def _one_change():
    """One change of the settings at a time. A command of the owner and a timer can come together: each reads the settings, changes its
    part and replaces the container, so one could write back what the other has just closed. Waits for its turn, a few seconds."""
    folder=os.open(base.ROOT/'vaultwarden',os.O_RDONLY|os.O_DIRECTORY)
    try:
        fcntl.flock(folder,fcntl.LOCK_EX)
        yield
    finally:os.close(folder)

def _vault_apply(values):
    """Save the settings and replace the container: from here on they count, although Vaultwarden needs a moment until it answers."""
    with _one_change():
        base.env_update('vaultwarden',values)
        base.compose('vaultwarden','up','-d','--pull','never')

def _vault_state():
    """`running|healthy` of the container with this name now, or an empty text while there is none."""
    result=subprocess.run(['docker','inspect','--format','{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}','mlsk-vaultwarden'],
                          capture_output=True,text=True)
    return '' if result.returncode else result.stdout.strip()

def _vault_ready():
    """Wait until Vaultwarden answers. Asked by name: another change may replace the container meanwhile, then the new one counts."""
    deadline=time.monotonic()+READY_MINUTES*60
    while True:
        state,_,health=_vault_state().partition('|')
        if state=='running' and health in ('healthy',''):return
        if time.monotonic()>deadline:
            base.abort('Vaultwarden did not start in '+str(READY_MINUTES)+' minutes. The new settings are saved. Look at its log:','mlsk logs vaultwarden')
        time.sleep(1)

def _through_bot():
    return os.environ.get('MLSK_ACTOR')=='telegram-bot'

def _by(done):
    """`Closed by rpi.`: who gave the command, for the person who reads the message somewhere else."""
    if _through_bot():return done+' through the Telegram bot'
    return done+' by '+(os.environ.get('SUDO_USER') or pwd.getpwuid(os.getuid()).pw_name)

def _tell(level,title,body):
    """A message about a door that was opened (warning) or closed again (recovery). Both go to the topic for what needs attention, so
    nobody misses one half. The bot answers in the chat itself: then the message goes only to ntfy. It never holds a token."""
    try:notifications.notify(level,title,body,strict=False,only='ntfy' if _through_bot() else None)
    except (OSError,RuntimeError,ValueError):pass

def _timer(unit,minutes=0,*command):
    """The one-time timer that ends a window, to the second (systemd would take up to a minute more). Without a command only the old one
    is stopped. Best effort: the periodic check ends the window when this one is lost."""
    start=['systemd-run','--on-active='+str(minutes)+'m','--timer-property=AccuracySec=1s','--unit='+unit,'/usr/local/bin/mlsk',*command]
    for argv in (['systemctl','stop',unit+'.timer'],['systemctl','reset-failed',unit+'.service'],start if command else []):
        if not argv:continue
        try:result=subprocess.run(argv,capture_output=True,timeout=30)
        except (OSError,subprocess.TimeoutExpired):return False
    return not command or result.returncode==0

@contextlib.contextmanager
def _again(doing,already):
    """Something that was so before: it is applied once more, and the line says that nothing changed."""
    with base.no_line(doing):yield
    _status('',already,'info')

def vault_signups_close():
    """Nobody else on the network may create a Vaultwarden account once the owner has one (R3, 11.4).

    Only registration is closed: invitations from an existing account stay possible. The installation closes it too, without a message:
    nobody opened it for a time.
    """
    opened=vault_admin.read_window(base.ROOT) is not None
    # The installation says how it is. For a person who closes it once more: nothing was open, the setting is only applied again.
    already=not opened and read_env(base.ROOT/'vaultwarden/.env').get('SIGNUPS_ALLOWED')=='false' and not os.environ.get('MLSK_PHASE') and not base.IN_LIST
    if already and not services.is_running('vaultwarden'):  # stopped on purpose: the setting counts from its next start
        _status('','Registration was closed already','info');return
    with _again('Closing the registration','Registration was closed already') if already else base.one_line('Closing the registration','Registration is closed, nobody else can create an account'):
        _vault_apply({'SIGNUPS_ALLOWED':'false'})
        if read_env(base.ROOT/'vaultwarden/.env').get('SIGNUPS_ALLOWED')!='false':
            base.abort('Vaultwarden still accepts new accounts. Check its settings:','mlsk logs vaultwarden')
        vault_admin.clear_window(base.ROOT)
        if not already:history.add('vault.signups_closed')
        if os.geteuid()==0:_timer(vault_admin.TIMER)
        if opened:_tell('recovery',SIGNUPS_CLOSED,_by('Closed')+'.')
        _vault_ready()

def _open_for(minutes,values,doing,window,unit,expire,title,by,stop):
    """Open a door for `minutes` and return (until, whether its timer is set).

    The end is saved before anything opens, so a lost connection never leaves it open; that first end has the time added that Vaultwarden
    may need to start. The real end counts from the moment it is ready, also when that part fails or is interrupted.
    """
    def end_after(count):
        return vault_admin.write_window(base.ROOT,count,window=window),_timer(unit,count,'internal',expire)
    end_after(minutes+READY_MINUTES)
    with base.no_line(doing):
        _vault_apply(values)
        try:_vault_ready()
        finally:
            until,scheduled=end_after(minutes)
            _tell('warning',title,'Until '+vault_admin.clock(until)+'. '+by+'.\nIf this was not you: '+stop)
    return until,scheduled

def vault_signups_open(minutes_text=None):
    """Let a new person create an account for a short time, then close again (11.4, V5)."""
    base.require_root()
    try:minutes=vault_admin.minutes_from(minutes_text)
    except vault_admin.VaultError as error:base.abort(str(error),'sudo mlsk vault signups open 30')
    if not services.is_running('vaultwarden'):base.abort('Start Vaultwarden first:','mlsk start vaultwarden')
    until,scheduled=_open_for(minutes,{'SIGNUPS_ALLOWED':'true'},'Opening the registration',vault_admin.WINDOW,vault_admin.TIMER,'vault-signups-expire',
        'Vaultwarden accepts new accounts',_by('Opened')+('' if _through_bot() else ' on this server'),'mlsk vault signups close')
    history.add('vault.signups_open',minutes=minutes)
    domain=load_setup()['domain']['name']
    _status('','Vaultwarden accepts new accounts '+vault_admin.spoken_window(until,minutes),'success')
    blank_line();print('  The new person opens this address and chooses Create account:')
    web_address('https://vault.'+domain)
    print('  If Vaultwarden wants to check the email address, the message is here:')
    web_address('https://mailpit.'+domain)
    print('  Registration closes by itself'+('' if scheduled else ' within five minutes after that time')+'. To close it now:')
    blank_line();_commands('mlsk vault signups close')

def _expire(window,setting,doing,title,body,event):
    """End a window whose time is over; called by its timer and by the periodic check, which tries again when this fails.

    The saved end time goes only when Vaultwarden runs with the new setting: until then every run applies it again. The message does not
    wait until Vaultwarden is ready, which can take a minute.
    """
    if not vault_admin.expired(base.ROOT,window=window):return
    try:
        # A Vaultwarden that was stopped on purpose is not started for this: the setting counts from its next start.
        if services.is_running('vaultwarden'):
            with base.no_line(doing):_vault_apply(setting)
        else:
            with _one_change():base.env_update('vaultwarden',setting)
    except (OSError,RuntimeError,subprocess.CalledProcessError):return
    vault_admin.clear_window(base.ROOT,window)
    history.add(event)
    _tell('recovery',title,body)

SIGNUPS_CLOSED='Vaultwarden registration is closed'
ADMIN_OFF='Vaultwarden admin page is off'

def vault_signups_expire():
    _expire(vault_admin.WINDOW,{'SIGNUPS_ALLOWED':'false'},'Closing the registration',SIGNUPS_CLOSED,'The time for new accounts is over.','vault.signups_closed')

def vault_admin_expire():
    _expire(vault_admin.ADMIN_WINDOW,{'ADMIN_TOKEN':''},'Turning off the admin page',ADMIN_OFF,'Its time is over.','vault.admin_off')

def _vault_hash(token):
    argv=['docker','compose',*compose_files.arguments(base.ROOT/'vaultwarden'),'exec','app','/vaultwarden','hash']
    return vault_admin.phc_hash(argv,token)

def vault_admin_enable(minutes_text=None):
    """Turn the admin page on for a limited time, with a new token that is shown once (C8, 20.4)."""
    base.require_root()  # for the timer that turns it off
    try:minutes=vault_admin.minutes_from(minutes_text,vault_admin.ADMIN_MINUTES)
    except vault_admin.VaultError as error:base.abort(str(error),'sudo mlsk vault admin enable 30')
    if not services.is_running('vaultwarden'):base.abort('Start Vaultwarden first:','mlsk start vaultwarden')
    token=vault_admin.new_token()
    try:hashed=_vault_hash(token)
    except vault_admin.VaultError as error:base.abort(str(error),'mlsk logs vaultwarden')
    until,scheduled=_open_for(minutes,{'ADMIN_TOKEN':hashed},'Turning on the admin page',vault_admin.ADMIN_WINDOW,vault_admin.ADMIN_TIMER,'vault-admin-expire',
        'Vaultwarden admin page is on',_by('Turned on')+' on this server','mlsk vault admin disable')
    history.add('vault.admin_on',minutes=minutes)
    _heading('VAULTWARDEN ADMIN PAGE')
    print('  The admin page is on '+vault_admin.spoken_window(until,minutes)+':')
    web_address('https://vault.'+load_setup()['domain']['name']+'/admin')
    print('  Sign in with this token:')
    blank_line();literal(token,indent='    ');blank_line()
    print('  It works only '+('until then' if scheduled else 'a few minutes longer')+', so you do not have to save it.')
    print('  To turn the page off now:')
    blank_line();_commands('mlsk vault admin disable')

@contextlib.contextmanager
def admin_page(server):
    """The admin page for one task of melSanKel, with a token that nobody sees; it is off again right after it. When that part is lost,
    the periodic check turns it off."""
    token=vault_admin.new_token();hashed=_vault_hash(token)
    vault_admin.write_window(base.ROOT,2*READY_MINUTES,window=vault_admin.ADMIN_WINDOW)
    try:
        _vault_apply({'ADMIN_TOKEN':hashed});_vault_ready()
        yield vault_admin.Page(server,token)
    finally:
        _vault_apply({'ADMIN_TOKEN':''})
        vault_admin.clear_window(base.ROOT,vault_admin.ADMIN_WINDOW)
        _vault_ready()

def vault_admin_disable():
    if not services.is_running('vaultwarden'):base.abort('Start Vaultwarden first:','mlsk start vaultwarden')
    was_on=bool(read_env(base.ROOT/'vaultwarden/.env').get('ADMIN_TOKEN'))
    with base.one_line('Turning off the admin page','The admin page is off') if was_on else _again('Turning off the admin page','The admin page was off already'):
        _vault_apply({'ADMIN_TOKEN':''})
        vault_admin.clear_window(base.ROOT,vault_admin.ADMIN_WINDOW)
        if os.geteuid()==0:_timer(vault_admin.ADMIN_TIMER)
        if was_on:history.add('vault.admin_off')
        if was_on:_tell('recovery',ADMIN_OFF,_by('Turned off')+'.')
        _vault_ready()

def vault_push_on():
    """Phones hear of a change at once. The settings are saved only when Bitwarden has accepted the ID and the key."""
    env=_push_settings()
    if not services.is_running('vaultwarden'):base.abort('Start Vaultwarden first:','mlsk start vaultwarden')
    _heading('VAULTWARDEN ON PHONES')
    print("  A change shows up at once on every phone. Bitwarden's server passes on only the signal that something changed, never your passwords.")
    blank_line()
    print('  1. Open https://bitwarden.com/host and enter your email address.')
    print('  2. Copy the ID and the key.')
    if env['PUSH_ENABLED']=='true':
        blank_line();print('  It is on already. A new ID and key replace the old ones.')
    while True:
        blank_line()
        identifier=ask('Installation ID (Enter = not now)',optional=True,check=vault_push.id_problem)
        if not identifier:return
        key=ask('Installation key',secret=True)
        try:
            with base.no_line('Asking Bitwarden'):values=vault_push.settings(identifier,key)
            break
        except vault_push.PushError as error:_status('',str(error),'error')
    with base.no_line('Restarting Vaultwarden'):
        _vault_apply(values);_vault_ready()
    history.add('vault.push_on')
    _status('','Phones are told about changes. Turn it off: sudo mlsk vault push off','success')
    print('  On every phone, log out of the Bitwarden app and log in again.')

def vault_push_off():
    if _push_settings()['PUSH_ENABLED']!='true':
        _status('','It was off already','info');return
    if services.is_running('vaultwarden'):
        with base.no_line('Restarting Vaultwarden'):_vault_apply(vault_push.OFF);_vault_ready()
    else:  # stopped on purpose: the setting counts from its next start
        with _one_change():base.env_update('vaultwarden',vault_push.OFF)
    history.add('vault.push_off')
    _status('','Phones are no longer told about changes','success')

def _push_settings():
    base.require_root()
    env=read_env(base.ROOT/'vaultwarden/.env')
    if 'PUSH_ENABLED' not in env:base.abort('This installation was made before Vaultwarden could tell phones about changes.')
    return env

def _setup_vault(q):
    q.add_argument('action', choices=['connect', 'sync', 'signups', 'admin', 'push'])
    q.add_argument('state', nargs='?')
    q.add_argument('minutes', nargs='?')

@registry.command('vault',also=('vaultwarden','bitwarden'),setup=_setup_vault, rows=[('ACCOUNTS AND SERVICES', 300, 'mlsk vault sync', 'Save service logins in Vaultwarden'), ('ACCOUNTS AND SERVICES', 310, 'sudo mlsk vault signups open [MINUTES]', 'Allow new accounts for a short time (closes itself, default 15)'), ('ACCOUNTS AND SERVICES', 350, 'mlsk vault signups close', 'Close new accounts now'), ('ACCOUNTS AND SERVICES', 360, 'sudo mlsk vault admin enable [MINUTES]', 'Turn on the Vaultwarden admin page for a short time (it turns off by itself, default 60)'), ('ACCOUNTS AND SERVICES', 365, 'mlsk vault admin disable', 'Turn off the admin page now'), ('ACCOUNTS AND SERVICES', 366, 'sudo mlsk vault push [off]', 'A change in Vaultwarden shows up at once on every phone')])
def _run_vault(a):
    if a.action=='signups':
        if a.state=='open':vault_signups_open(a.minutes)
        elif a.state=='close' and a.minutes is None:vault_signups_close()
        else:base.abort('Use one of:','sudo mlsk vault signups open [MINUTES]','mlsk vault signups close')
    elif a.action=='admin':
        if a.state=='enable':vault_admin_enable(a.minutes)
        elif a.state=='disable' and a.minutes is None:vault_admin_disable()
        else:base.abort('Use one of:','sudo mlsk vault admin enable [MINUTES]','mlsk vault admin disable')
    elif a.action=='push':
        if a.state is None:vault_push_on()
        elif a.state=='off' and a.minutes is None:vault_push_off()
        else:base.abort('Use one of:','sudo mlsk vault push','sudo mlsk vault push off')
    else:vault_sync(base.ROOT,base.apps(),read_env)

def _setup_vault_open(q):
    q.add_argument('answer',type=int);q.add_argument('number',choices=['one','more'])

@registry.command('vault-open', internal=True, setup=_setup_vault_open)
def _run_vault_open(a):
    """For src/vault_session.py: the session goes to the command that asked for it."""
    what='new password' if a.number=='one' else 'new passwords'
    try:session=vault_sign_in(f'Sign in to Vaultwarden first, so that the {what} can be saved there.')
    except (interaction.Paused,KeyboardInterrupt,EOFError):  # the command that asked says what follows
        after_ctrl_c();print();raise SystemExit(3)
    with os.fdopen(a.answer,'w') as answer:answer.write(session)

@registry.command('vault-save', internal=True)
def _run_vault_save(a):
    session=os.environ.pop('BW_SESSION','')
    if not session:raise SystemExit('Run: mlsk vault sync')
    vault_save_later(base.ROOT,base.apps(),read_env,session)

def _run_expire(expire):
    """For the timer of a window. While a backup runs nothing is restarted: the periodic check does it afterwards."""
    base.require_root()
    with contextlib.suppress(RuntimeError),backup_manager.operation_lock():expire()

@registry.command('vault-admin-expire', internal=True)
def _run_vault_admin_expire(a):
    _run_expire(vault_admin_expire)

@registry.command('vault-signups-expire', internal=True)
def _run_vault_signups_expire(a):
    _run_expire(vault_signups_expire)
