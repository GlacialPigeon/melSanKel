"""Uptime Kuma and AutoKuma: monitors and notification channels."""
import contextlib, json, os, subprocess, sys, time
from terminal_format import blank_line, status as _status
from terminal_format import output as print
import catalogue
from catalogue import read_env
import kuma_api
from interaction import ask
import cli.registry as registry
import cli.base as base
import cli.services as services

MONITOR_VERIFY_SECONDS=150

MONITOR_RETRY_WAIT=10

def monitor(slug,active):
    base.app(slug)
    p=base.ROOT/'autokuma/monitors'/(slug+'.json')

    if not p.exists():
        return

    m=json.loads(p.read_text())
    m['active']=active
    p.write_text(json.dumps(m,indent=2,ensure_ascii=False)+'\n')

    credentials_path=base.ROOT/'autokuma/.env'

    if credentials_path.exists() and services.is_running('uptime-kuma'):
        credentials=read_env(credentials_path)
        username=credentials.get('AUTOKUMA__KUMA__USERNAME','')
        password=credentials.get('AUTOKUMA__KUMA__PASSWORD','')

        if username and password:
            script=r'''
const fs = require('fs');
const { io } = require('socket.io-client');

const data = JSON.parse(fs.readFileSync(0, 'utf8'));

const socket = io('http://127.0.0.1:3001', {
    reconnection: false,
    timeout: 15000
});

let finished = false;
const timer = setTimeout(() => finish(false), 30000);

function finish(ok) {
    if (finished) return;
    finished = true;
    clearTimeout(timer);
    socket.disconnect();
    process.stdout.write(ok ? 'VERIFIED' : 'FAILED');
    process.exit(ok ? 0 : 1);
}

// Kuma 2 can be slow to announce the login on a small machine: after 5 seconds the login is sent anyway.
let loginSent = false;
function sendLogin() {
    if (loginSent) return;
    loginSent = true;
    socket.timeout(15000).emit('login',
        {
            username: data.username,
            password: data.password
        },
        (err, response) => {
            if (err || !response || response.ok !== true) {
                finish(false);
            }
        }
    );
}
socket.once('loginRequired', sendLogin);
socket.once('connect', () => setTimeout(sendLogin, 5000));

socket.once('monitorList', list => {
    const matches = Object.values(list || {}).filter(
        item => item.name === data.name &&
                item.url === data.url
    );

    if (matches.length !== 1) return finish(false);

    const target = matches[0];
    const id = Number(target.id);

    if (!Number.isInteger(id) || id < 1) {
        return finish(false);
    }

    const current = target.active === true ||
                    Number(target.active) === 1;

    const verify = () => socket.timeout(10000).emit(
        'getMonitor',
        id,
        (err, response) => {
            const item = response && response.monitor;

            const verified = !err &&
                response.ok === true &&
                item &&
                (item.active === true ||
                 Number(item.active) === 1) === data.active;

            finish(Boolean(verified));
        }
    );

    if (current === data.active) {
        return verify();
    }

    const action = data.active
        ? 'resumeMonitor'
        : 'pauseMonitor';

    socket.timeout(15000).emit(
        action,
        id,
        (err, response) => {
            if (err || !response || response.ok !== true) {
                return finish(false);
            }

            verify();
        }
    );
});

socket.once('connect_error', () => finish(false));
socket.once('disconnect', () => finish(false));
'''

            data={
                'username':username,
                'password':password,
                'name':m['name'],
                'url':m['url'],
                'active':active
            }

            # AutoKuma creates the monitor at its next sync, and a slow Kuma answers late: ask again for a while.
            deadline=time.monotonic()+MONITOR_VERIFY_SECONDS
            while True:
                try:
                    result=base.compose(
                        'uptime-kuma',
                        'exec','-T','app','node','-e',script,
                        input=json.dumps(data),
                        capture_output=True,
                        text=True,
                        timeout=40
                    )
                    verified=not result.returncode and result.stdout.strip()=='VERIFIED'
                except (OSError,subprocess.CalledProcessError,subprocess.TimeoutExpired):
                    verified=False
                if verified:break
                if time.monotonic()+MONITOR_RETRY_WAIT>=deadline:
                    raise RuntimeError(
                        'Uptime Kuma monitoring could not be verified: '+slug
                        +'. AutoKuma may still be starting; check: mlsk logs autokuma'
                    )
                time.sleep(MONITOR_RETRY_WAIT)

def delete_monitor(slug):
    """Remove the monitor of one application from Uptime Kuma. True when it is gone or was never there.

    The AutoKuma file goes first, so that AutoKuma does not make the monitor again. AutoKuma itself keeps
    monitors whose file is gone (ON_DELETE=keep), so Kuma is asked to delete it by name and address.
    """
    path=base.ROOT/'autokuma/monitors'/(slug+'.json')
    if not path.is_file() or path.is_symlink():
        return True
    try:
        monitor_file=json.loads(path.read_text())
        name,address=monitor_file['name'],monitor_file['url']
    except (OSError,ValueError,KeyError):
        return False
    path.unlink()
    credentials=read_env(base.ROOT/'autokuma/.env')
    username=credentials.get('AUTOKUMA__KUMA__USERNAME','');password=credentials.get('AUTOKUMA__KUMA__PASSWORD','')
    if not username or not password or not services.is_running('uptime-kuma'):
        return False
    try:
        kuma_api.delete_monitor(_kuma_runner,username,password,name,address)
    except kuma_api.KumaError:
        return False
    return True

def _kuma_runner(script,payload):
    """Run the Socket.IO script of kuma_api inside the Kuma container (its client is already there)."""
    try:
        result=base.compose('uptime-kuma','exec','-T','app','node','-e',script,input=payload,capture_output=True,text=True,timeout=170)
    except subprocess.CalledProcessError as failure:
        return failure.returncode,failure.stdout or '',failure.stderr or ''
    except (OSError,subprocess.TimeoutExpired) as failure:
        return 1,'',type(failure).__name__
    return result.returncode,result.stdout,result.stderr

def kuma_login_valid(values):
    return kuma_api.login_valid(_kuma_runner,values.get('AUTOKUMA__KUMA__USERNAME',''),values.get('AUTOKUMA__KUMA__PASSWORD',''))

def kuma_login_state(values):
    """'ok', 'refused' or 'silent' for the saved login (a slow Kuma is not a wrong password)."""
    return kuma_api.login_check(_kuma_runner,values.get('AUTOKUMA__KUMA__USERNAME',''),values.get('AUTOKUMA__KUMA__PASSWORD',''))

def autokuma_ready():
    values=read_env(base.ROOT/'autokuma/.env')
    return services.is_running('autokuma') and kuma_login_valid(values)

def login_kuma():
    """Manual login: an account exists that melSanKel did not create, or its password is lost."""
    values=read_env(base.ROOT/'autokuma/.env')
    print('  Sign in with your account of Uptime Kuma, so that melSanKel can add its monitors.')
    while True:
        blank_line()
        e={**values,'AUTOKUMA__KUMA__USERNAME':ask('Username'),
           'AUTOKUMA__KUMA__PASSWORD':ask('Password',secret=True,strip=False)}
        state=kuma_login_state(e)
        if state=='ok':break
        _status('','The username or password is wrong' if state=='refused' else 'Uptime Kuma does not answer. Wait a little and try again','error')
    base.env_update('autokuma',{'AUTOKUMA__KUMA__USERNAME':e['AUTOKUMA__KUMA__USERNAME'],'AUTOKUMA__KUMA__PASSWORD':e['AUTOKUMA__KUMA__PASSWORD']})

KUMA_RETRIES=2

KUMA_RETRY_WAIT=10

def _kuma_saved_login_recovers(values):
    """The account melSanKel created is saved at once. When Kuma does not answer a login, ask again a little
    later instead of asking the owner for a password that melSanKel already has. A refusal ends this."""
    if not values.get('AUTOKUMA__KUMA__USERNAME') or not values.get('AUTOKUMA__KUMA__PASSWORD'):return False
    state='silent'
    for _ in range(KUMA_RETRIES):
        time.sleep(KUMA_RETRY_WAIT)
        state=kuma_login_state(values)
        if state=='ok':return True
        if state=='refused':return False
    raise RuntimeError('Uptime Kuma does not answer a login (the account exists, its password is saved). Check: mlsk logs uptime-kuma, then resume: bash install.sh continue')

def kuma_setup(repair=False):
    """Create the Uptime Kuma account (K4), set the history and the time zone (K5, K7) and start AutoKuma.

    The password is random and goes to autokuma/.env, from where `mlsk vault connect` copies it to
    Vaultwarden. When an account exists that melSanKel did not create, you are asked for its login.
    `repair`: the line at the end also says that the link works, because that is what was repaired.
    """
    values=read_env(base.ROOT/'autokuma/.env')
    if not kuma_login_valid(values) and not _kuma_saved_login_recovers(values):
        try:
            needed=kuma_api.need_setup(_kuma_runner)
        except kuma_api.KumaError as error:
            raise RuntimeError(str(error)+'. Check the service with: mlsk logs uptime-kuma') from None
        if needed:
            username,secret=catalogue.USER,catalogue.password(24)
            try:
                kuma_api.create_account(_kuma_runner,username,secret)
            except kuma_api.KumaError as error:
                raise RuntimeError(str(error)+'. The account was not created; resume with: bash install.sh continue') from None
            # Saved at once: the account exists now and its password is nowhere else.
            base.env_update('autokuma',{'AUTOKUMA__KUMA__USERNAME':username,'AUTOKUMA__KUMA__PASSWORD':secret})
            if not base.IN_LIST:
                _status('','Uptime Kuma account created for '+username,'success')
                print('  Save its password in Vaultwarden with: mlsk vault sync')
        elif sys.stdin.isatty():
            print('  Uptime Kuma has an account that melSanKel did not create.')
            login_kuma()
        else:
            raise RuntimeError('Uptime Kuma has an account that melSanKel did not create. Sign in with it: mlsk autokuma-login')
    values=read_env(base.ROOT/'autokuma/.env')
    try:
        kuma_api.configure(_kuma_runner,values['AUTOKUMA__KUMA__USERNAME'],values['AUTOKUMA__KUMA__PASSWORD'],catalogue.TZ,[])
    except kuma_api.KumaError as error:
        raise RuntimeError(str(error)) from None
    with base.one_line('Starting AutoKuma','Uptime Kuma is connected, AutoKuma is running') if repair else contextlib.nullcontext():
        services.start('autokuma')
    if not services.is_running('autokuma'):raise RuntimeError('AutoKuma did not start.')

def kuma_channels(replace=(),announce=True):
    """Uptime Kuma sends its alerts through the selected channels: ntfy (topic lab-alerts) and/or Telegram (20.1)."""
    values=read_env(base.ROOT/'autokuma/.env')
    if not values.get('AUTOKUMA__KUMA__USERNAME') or not values.get('AUTOKUMA__KUMA__PASSWORD'):
        raise RuntimeError('Uptime Kuma has no account for melSanKel yet. Run: mlsk kuma-setup')
    channel,wanted=catalogue.CHANNEL,[]
    if channel in ('ntfy','both'):
        token=read_env(base.ROOT/'ntfy/.env').get('NTFY_PUBLISHER_TOKEN','')
        if not token:raise RuntimeError('ntfy has no publisher token yet. Run: mlsk internal ntfy-init')
        wanted.append(kuma_api.ntfy_notification(token))
    if channel in ('telegram','both'):
        path=base.ROOT/'_lab/telegram.json'
        if path.exists():
            saved=json.loads(path.read_text());wanted.append(kuma_api.telegram_notification(saved['token'],saved['chat_id']))
        elif channel=='telegram':
            raise RuntimeError('Telegram is not set up yet. Run: mlsk telegram setup')
    try:
        with base.no_line('Connecting the alerts'):
            result=kuma_api.configure(_kuma_runner,values['AUTOKUMA__KUMA__USERNAME'],values['AUTOKUMA__KUMA__PASSWORD'],catalogue.TZ,wanted,replace=replace)
    except kuma_api.KumaError as error:
        raise RuntimeError(str(error)) from None
    if not announce:return
    names=sorted({n.replace('melSanKel ','') for n in result['added']+result['existing']+result.get('updated',[])},key=str.casefold)
    # In the installation the other senders are set up by now, so the line is about all alerts.
    _status('',('Alerts' if os.environ.get('MLSK_PHASE') else 'Uptime Kuma alerts')+' go to '+' and '.join(names),'success')

def _kuma_push(token,message):
    """Report to an Uptime Kuma push monitor from inside the Kuma container (its address is internal)."""
    url=kuma_api.push_url(token,True,message)
    script="const fs=require('fs');const url=JSON.parse(fs.readFileSync(0,'utf8')).url;require('http').get(url,r=>process.exit(r.statusCode===200?0:1)).on('error',()=>process.exit(1));"
    base.compose('uptime-kuma','exec','-T','app','node','-e',script,input=json.dumps({'url':url}),capture_output=True,text=True,timeout=60)

@registry.command('autokuma-login', docker=True, rows=[('ADVANCED', 920, 'mlsk autokuma-login', 'Connect Uptime Kuma when you created its account yourself or changed its password')])
def _run_autokuma_login(a):
    login_kuma()
    with base.one_line('Starting AutoKuma','Uptime Kuma is connected, AutoKuma is running'):services.start('autokuma')

@registry.command('kuma-setup', docker=True, rows=[('ADVANCED', 900, 'mlsk kuma-setup', 'Create the account of Uptime Kuma and connect it')])
def _run_kuma_setup(a):
    kuma_setup(repair=not base.IN_LIST)

@registry.command('kuma-channels', docker=True, rows=[('ADVANCED', 910, 'mlsk kuma-channels', 'Send Uptime Kuma alerts to ntfy and Telegram')])
def _run_kuma_channels(a):
    kuma_channels()

@registry.command('autokuma-status', internal=True)
def _run_autokuma_status(a):
    sys.exit(0 if autokuma_ready() else 1)
