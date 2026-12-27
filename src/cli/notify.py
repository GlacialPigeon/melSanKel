"""ntfy and notification commands."""
import os, subprocess, sys, time
from terminal_format import after_input, blank_line, columns, command_block as _commands, heading as _heading, status as _status, web_address
from terminal_format import output as print
import catalogue
import channels
import compose_files
from catalogue import read_env
import history
import notifications
import plugins
import cli.registry as registry
import cli.base as base
import cli.services as services

def _ntfy_runner(args,password=None):
    """Run `ntfy ARGS` inside the container; the password travels as an environment variable."""
    argv=['docker','compose',*compose_files.arguments(base.ROOT/'ntfy'),'exec','-T']
    env=dict(os.environ)
    if password:
        argv+=['-e','NTFY_PASSWORD'];env['NTFY_PASSWORD']=password
    try:
        result=subprocess.run([*argv,'app','ntfy',*args],capture_output=True,text=True,env=env,timeout=60)
    except (OSError,subprocess.TimeoutExpired) as exc:
        return 1,type(exc).__name__
    return result.returncode,(result.stdout or '')+(result.stderr or '')

def ntfy_init():
    """Create the ntfy users, the access rules and the publisher token once (20.3). Secrets stay in ntfy/.env."""
    import ntfy_admin
    e=read_env(base.ROOT/'ntfy/.env');marker=base.ROOT/'ntfy/data/cache/.admin-initialized'
    if e.get('NTFY_WEB_PUSH_PUBLIC_KEY')=='':  # the compose file of this installation knows the setting, and there are no keys yet
        keys=ntfy_admin.browser_keys(_ntfy_runner)
        if keys:
            base.env_update('ntfy',keys)
            # ntfy was started and named just before, so this second start is not another line of the list.
            with base.no_line('Starting ntfy'):base.compose('ntfy','up','-d','--wait','--wait-timeout','180','--pull','never')
    if marker.exists() and e.get('NTFY_PUBLISHER_TOKEN') and notifications.ntfy_token_valid():return
    token=ntfy_admin.provision(_ntfy_runner,e)
    if token!=e.get('NTFY_PUBLISHER_TOKEN'):base.env_update('ntfy',{'NTFY_PUBLISHER_TOKEN':token})
    marker.parent.mkdir(parents=True,exist_ok=True)
    marker.write_text('ntfy-users-created\n');marker.chmod(0o600)
    if not base.IN_LIST:print('  ntfy: users '+', '.join(name for name,_,_ in ntfy_admin.users(e))+' and the publisher token are ready.')

def ntfy_ready():
    """Step 8: what ntfy is and how to sign in. The topics are on the account already, and one message is waiting there."""
    user=read_env(base.ROOT/'ntfy/.env')['NTFY_ADMIN_USER']
    _heading('NTFY')
    also='also ' if len(channels.chosen(notifications.channel()))>1 else ''
    print('  melSanKel '+also+'sends your alerts to ntfy, which runs on this server.')
    print('  You can read them in the browser:')
    web_address('https://ntfy.'+catalogue.DOMAIN)
    # both blocks start their texts in the same column
    columns([('Username'.ljust(len('lab-alerts')),user),('Password','saved in Vaultwarden')],indent='    ')
    print()
    columns([('lab-alerts','shows what needs attention'),('lab-info','shows updates and other news')],indent='    ')
    print()
    try:notifications.subscribe_ntfy()
    except (OSError,RuntimeError,KeyError,ValueError):
        _status('','The topics could not be added to your account. Add lab-alerts and lab-info in ntfy yourself.','warning')
    try:
        notifications.send_ntfy('melSanKel · Test notification','Your alerts arrive here.',topic='lab-alerts')
        _status('','ntfy is ready, a test message was sent','success')
    except (OSError,RuntimeError):
        _status('','ntfy did not accept the test message. Look at: mlsk logs ntfy','warning')

def notify(title,message):
    """One message to every chosen channel, and for each of them whether it was sent. Exit status 1 when one failed."""
    names={module.ID:module.LABEL for module in plugins.load('notifiers')}
    results=notifications.notify('info',title,message,strict=False)
    for channel,result in results.items():
        if result=='SENT':_status('','Sent to '+names[channel],'success')
        elif result!='MUTED':_status('','Not sent to '+names[channel],'error')
    muted=[names[channel] for channel,result in results.items() if result=='MUTED']
    if muted:
        import notify_mute
        state=notify_mute.active(base.ROOT)
        until=' until '+time.strftime('%H:%M',time.localtime(state['until'])) if state else ''
        _status('',f'Not sent to {" and ".join(muted)}, messages are muted{until}. End it in the Telegram bot: /mute_off','warning')
    if 'FAILED' in results.values():raise SystemExit(1)

@registry.command('ntfy-init', internal=True)
def _run_ntfy_init(a):
    ntfy_init()

@registry.command('ntfy-ready', internal=True)
def _run_ntfy_ready(a):
    ntfy_ready()

@registry.command('ntfy-rotate', rows=[('NOTIFICATIONS AND CHECKS', 392, 'sudo mlsk ntfy-rotate', 'New ntfy publisher token and new phone password everywhere')])
def _run_ntfy_rotate(a):
    ntfy_rotate()

@registry.command('ntfy-test', docker=True, rows=[('ADVANCED', 930, 'mlsk ntfy-test', 'Send a test to both ntfy topics (lab-alerts and lab-info)')])
def _run_ntfy_test(a):
    for topic in catalogue.NTFY_TOPICS:
        notifications.send_ntfy('melSanKel test · '+topic,'Test notification for the topic '+topic,topic=topic)
    _status('  ✓', 'ntfy test sent to '+' and '.join(catalogue.NTFY_TOPICS), 'success')

DEVICE_USE=('sudo mlsk ntfy-device add NAME','sudo mlsk ntfy-device remove NAME','sudo mlsk ntfy-device list')

def _setup_device(q):
    q.add_argument('action',choices=['add','remove','list'])
    q.add_argument('name',nargs='?')

@registry.command('ntfy-device',setup=_setup_device,docker=True,rows=[('NOTIFICATIONS AND CHECKS',385,DEVICE_USE[0],'Let a NAS, a script or another device send messages'),
                                                                      ('NOTIFICATIONS AND CHECKS',386,DEVICE_USE[1],'Its token stops working'),
                                                                      ('NOTIFICATIONS AND CHECKS',387,DEVICE_USE[2],'The devices that can send messages')])
def _run_ntfy_device(a):
    import ntfy_admin
    base.require_root()
    if (a.action=='list')==bool(a.name):base.abort('Use one of:',*DEVICE_USE)
    if not services.is_running('ntfy'):base.abort('ntfy is not running.','mlsk start ntfy')
    try:
        known=ntfy_admin.devices(_ntfy_runner)
        if a.action=='list':
            for name in known:print('  '+name)
            if not known:_status('','No device can send messages yet','info')
        elif a.action=='remove':
            if a.name not in known:
                base.abort(f'There is no device {a.name}.'+(' The devices are: '+', '.join(known)+'.' if known else ''))
            ntfy_admin.remove_device(_ntfy_runner,a.name)
            history.add('messages.device_removed',name=a.name)
            _status('',f'{a.name} can no longer send messages','success')
        else:_add_device(a.name,known)
    except ntfy_admin.NtfyError as error:base.abort(str(error),'mlsk logs ntfy')

def _add_device(name,known):
    import ntfy_admin
    if not ntfy_admin.DEVICE.fullmatch(name):base.abort('Use small letters, digits, - and _ for the name, for example:','sudo mlsk ntfy-device add nas')
    if name in known:base.abort(f'{name} is there already. For a new token, remove it first:','sudo mlsk ntfy-device remove '+name)
    if name in {user for user,_,_ in ntfy_admin.users(read_env(base.ROOT/'ntfy/.env'))}:base.abort(f'ntfy uses the name {name} itself. Choose another one.')
    token=ntfy_admin.add_device(_ntfy_runner,name,catalogue.password())
    history.add('messages.device_added',name=name)
    _status('',f'{name} can send messages','success')
    blank_line();columns([('Address','https://ntfy.'+catalogue.DOMAIN+'/'+ntfy_admin.DEVICE_TOPIC),('Token',token)]);blank_line()
    print('  The token is shown only now. Enter both on the device.')
    print('  Remove it: sudo mlsk ntfy-device remove '+name)

def ntfy_rotate():
    """A new publisher token and a new password for the phones (5.8). The new token is in place everywhere before the old one is removed."""
    import ntfy_admin
    base.require_root()
    if not services.is_running('ntfy'):base.abort('ntfy is not running.','mlsk start ntfy')
    env=read_env(base.ROOT/'ntfy/.env')
    old=env.get('NTFY_PUBLISHER_TOKEN','')
    if not old or not env.get('NTFY_READER_PASSWORD'):base.abort('ntfy has no users yet.','mlsk internal ntfy-init')
    password=catalogue.password()
    try:
        ntfy_admin.new_password_for_reader(_ntfy_runner,env,password)
        token=ntfy_admin.add_token(_ntfy_runner,env)
    except ntfy_admin.NtfyError as error:base.abort(str(error),'sudo mlsk ntfy-rotate')
    base.env_update('ntfy',{'NTFY_READER_PASSWORD':password,'NTFY_PUBLISHER_TOKEN':token})
    history.add('messages.passwords')
    _status('','ntfy has a new token, and the phones a new password','success')
    changed,problems=[],[]
    try:
        with base.no_line("Updating What's Up Docker"):
            if notifications.set_wud_ntfy_token(token) and services.is_running('wud'):base.compose('wud','up','-d','--pull','never')
        changed.append("What's Up Docker")
    except (RuntimeError,OSError,subprocess.CalledProcessError) as error:problems.append("What's Up Docker keeps the old token: "+str(error).split('\n')[0])
    if services.is_running('uptime-kuma'):
        import cli.kuma as kuma
        try:kuma.kuma_channels(replace=['melSanKel ntfy'],announce=False);changed.append('Uptime Kuma')
        except (RuntimeError,OSError,subprocess.CalledProcessError) as error:problems.append('Uptime Kuma keeps the old token: '+str(error).split('\n')[0])
    if changed:_status('',' and '.join(changed)+(' use' if len(changed)>1 else ' uses')+' the new token','success')
    for text in problems:_status('',text,'warning')
    if problems:
        # The senders above still need it.
        print('  The old token stays valid. When this is fixed, run again: sudo mlsk ntfy-rotate')
    else:
        try:
            ntfy_admin.remove_other_tokens(_ntfy_runner,env,token)
            _status('','The old token no longer works','success')
        except ntfy_admin.NtfyError as error:_status('',str(error)+' The old token still works.','warning')
    saved=_save_phone_password()
    if not saved:
        _status('','The new phone password is not in Vaultwarden yet. Save it with:','warning')
        blank_line();_commands('mlsk vault sync')
    blank_line()
    print('  On every phone, change the password of the user '+env['NTFY_READER_USER']+' in ntfy.')
    if saved:print('  It is in Vaultwarden, entry "ntfy (phones)".')

def _save_phone_password():
    """`mlsk vault sync` as the regular user: the CLI of Vaultwarden keeps its data in that home folder and refuses root. It asks for the login."""
    if not sys.stdin.isatty():return False
    # It starts with a blank line of its own, and what it writes last is not blank.
    sys.stdout.flush()
    done=subprocess.run(['sudo','-H','-u',catalogue.USER,'/usr/local/bin/mlsk','vault','sync']).returncode==0
    after_input()
    return done

def _setup_notify(q):
    q.add_argument('title')
    q.add_argument('message')

@registry.command('notify', setup=_setup_notify, rows=[('NOTIFICATIONS AND CHECKS', 380, 'mlsk notify TITLE MESSAGE', 'Test selected notification channels')])
def _run_notify(a):
    notify(a.title,a.message)

@registry.command('wud-setup', internal=True)
def _run_wud_setup(a):
    notifications.configure_wud()
    if not os.environ.get('MLSK_PHASE'):return services.start('wud')
    with base.no_line('Connecting the alerts'):services.start('wud')
