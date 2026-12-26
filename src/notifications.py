"""Selected ntfy/Telegram channels and local system alert state."""
from __future__ import annotations
import plugins
import base64
import contextlib
import datetime as dt
from interaction import ask, choice
from terminal_format import Progress, blank_line, command_block, format_age, heading as _heading, status as _status, web_address
from terminal_format import output as print
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import catalogue
import file_owner
import pinned_https
from setup_config import load
from catalogue import NTFY_TOPICS, read_env, write_env


def root():
    return Path(load()['paths']['stacks_dir'])


def selected(setting,name):
    """True when the saved channel setting ('ntfy', 'telegram', 'both') includes this channel."""
    return setting==name or setting=='both'


def channel():
    return load().get('notifications',{}).get('channel','ntfy')


def _save(path, data):
    fd,temp=tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(data,stream,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        os.chmod(temp,0o600);file_owner.as_folder(temp,path);os.replace(temp,path)
    finally:Path(temp).unlink(missing_ok=True)


class RateLimited(RuntimeError):
    """Telegram answered 429 with `retry_after` seconds to wait."""
    def __init__(self,retry_after):
        super().__init__('Telegram rate limit.')
        self.retry_after=retry_after


TELEGRAM_API='https://api.telegram.org'  # a test points it at a local fake server


def telegram_request(token, method, data=None):
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+',token):
        raise ValueError('Invalid Telegram bot token.')
    request=urllib.request.Request(TELEGRAM_API+'/bot'+token+'/'+method,
        data=json.dumps(data or {}).encode(),headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request,timeout=25,context=ssl.create_default_context()) as response:
            result=json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code==429:
            try:wait=int(json.load(exc).get('parameters',{}).get('retry_after',1))
            except (ValueError,OSError,AttributeError):wait=1
            raise RateLimited(wait) from None
        refused=RuntimeError(f'Telegram request failed (HTTP {exc.code}). Check the token and internet connection.')
        refused.code=exc.code
        raise refused from None
    except (urllib.error.URLError,ValueError,OSError) as exc:
        reason=str(getattr(exc,'reason',None) or exc)[:80]
        raise RuntimeError(f'Telegram request failed ({reason}). Check the token and internet connection.') from None
    if not result.get('ok'):
        raise RuntimeError('Telegram rejected the request.')
    return result['result']


def enable_telegram_channel():
    """Telegram was set up after the installation chose ntfy only: both channels are used from now on."""
    from setup_config import config_path, load as load_config, save
    config=load_config()
    if config.get('notifications',{}).get('channel','ntfy')=='ntfy':
        config['notifications']['channel']='both'
        save(config_path(),config,replace=True)
        catalogue.CHANNEL='both'  # read when the command started; Uptime Kuma is set up from it later in the same command


def telegram_record():
    """The saved connection {token, chat_id, user_id}, or None."""
    try:
        return json.loads((root()/'_lab/telegram.json').read_text())
    except (OSError,ValueError):
        return None


def save_telegram(record):
    _save(root()/'_lab/telegram.json',record)


def setup_telegram():
    """Connect Telegram with a one-time code (T2); the channel becomes `both` when only ntfy was chosen."""
    import telegram_setup
    _heading('TELEGRAM')

    @contextlib.contextmanager
    def waiting():
        with Progress('Waiting for you') as progress:
            yield progress
            progress.clear()

    prepared=['telegram_token']  # a token from --answers is used once; one that was refused is typed

    def problem(text,again):
        _status('',text,'error')
        print('\n  [1] '+again+'\n  [2] '+('Pause installation' if os.environ.get('MLSK_PHASE') else 'Stop')+'\n')
        try:selected=choice(('1','2'))
        except EOFError:return False
        blank_line()
        return selected=='1'

    def another(username):
        # Only a person at a terminal is asked: a step of the installation that runs again keeps the bot.
        if os.environ.get('MLSK_PHASE') or not sys.stdin.isatty():return False
        print('\n  [1] Keep '+('@'+username if username else 'this bot')+'\n  [2] Connect another bot\n')
        try:selected=choice(('1','2'))
        except EOFError:return False
        blank_line()
        return selected=='2'

    def log(text):
        from cli.base import _operations_log
        from redact import redact_secrets
        _operations_log(redact_secrets(text))
    done=telegram_setup.setup(
        telegram_request,
        ask=lambda what:ask(what,secret=True,key=prepared.pop() if prepared else None),problem=problem,
        say=lambda text:print('  '+text if text else ''),
        status=lambda text:_status('',text,'success'),
        link=web_address,waiting=waiting,
        saved=telegram_record(),save=save_telegram,another=another,log=log)
    if done:enable_telegram_channel()
    return done


def bot_hint():
    """Connecting Telegram gives the alerts only. The bot that answers /help and /status is a separate switch."""
    import telegram_bot
    if not telegram_bot.settings(root())['enabled']:
        print('  The bot that answers commands, such as /status, is off. Turn it on with:')
        blank_line();command_block('sudo mlsk telegram bot enable')


def set_wud_telegram(record):
    """The bot token and the chat in the notices of WUD (T4); every other value of the file stays."""
    path=root()/'wud/notifications.env'
    values=read_env(path) if path.exists() else {}
    changed=False
    for key in list(values):
        if not key.startswith('WUD_TRIGGER_TELEGRAM_'):continue
        for end,value in (('_BOTTOKEN',record['token']),('_CHATID',str(record['chat_id']))):
            if key.endswith(end) and values[key]!=value:values[key]=value;changed=True
    if changed:
        with tempfile.TemporaryDirectory(prefix='.wud-notifications-',dir=path.parent) as temporary:
            candidate=Path(temporary)/'notifications.env'
            write_env(candidate,values,literal=True);file_owner.as_folder(candidate,path);os.replace(candidate,path)
        path.chmod(0o600)
    return changed


def set_wud_ntfy_token(token):
    """The new publisher token in the notices of WUD (5.8); every other value of the file stays."""
    path=root()/'wud/notifications.env'
    values=read_env(path) if path.exists() else {}
    changed=False
    for key in list(values):
        if key.startswith('WUD_TRIGGER_NTFY_') and key.endswith('_AUTH_TOKEN') and values[key]!=token:
            values[key]=token;changed=True
    if changed:
        with tempfile.TemporaryDirectory(prefix='.wud-notifications-',dir=path.parent) as temporary:
            candidate=Path(temporary)/'notifications.env'
            write_env(candidate,values,literal=True);file_owner.as_folder(candidate,path);os.replace(candidate,path)
        path.chmod(0o600)
    return changed


# One shared look for every notification (33.1). Telegram has no priorities,
# so a level maps to sound (critical, warning, recovery) or silence (info).
LEVELS={
    'critical':{'priority':5,'tag':'rotating_light','emoji':'\U0001F6A8','silent':False,'kind':'error'},
    'warning':{'priority':4,'tag':'warning','emoji':'\u26A0\uFE0F','silent':False,'kind':'warning'},
    'recovery':{'priority':3,'tag':'white_check_mark','emoji':'\u2705','silent':False,'kind':'success'},
    'info':{'priority':2,'tag':'information_source','emoji':'\u2139\uFE0F','silent':True,'kind':'info'},
}
TELEGRAM_LIMIT=4096
_telegram_last_sent=0.0


def _level(level):
    if level not in LEVELS:raise ValueError('Unknown notification level: '+str(level))
    return LEVELS[level]


def _html_escape(value):
    """Names of apps or subjects of e-mails must not break the HTML message."""
    return str(value).replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')


def telegram_text(level,title,body,url=None):
    """Bold title, plain body, optional link last; always within Telegram's limit."""
    emoji=_level(level)['emoji']
    head=f'{emoji} <b>{_html_escape(title)}</b>'
    tail=('\n'+_html_escape(url)) if url else ''
    room=TELEGRAM_LIMIT-len(head)-len(tail)-1
    body=_html_escape(body)
    if len(body)>room:
        body=body[:max(0,room-1)].rstrip()+'\u2026'
    return head+('\n'+body if body else '')+tail


def _telegram_send(token,chat_id,text,silent):
    """One message; waits for the gap between messages and for `retry_after`."""
    global _telegram_last_sent
    payload={'chat_id':chat_id,'text':text,'parse_mode':'HTML','disable_notification':silent,'disable_web_page_preview':True}
    for attempt in range(3):
        gap=1.0-(time.monotonic()-_telegram_last_sent)
        if gap>0:time.sleep(gap)
        try:
            telegram_request(token,'sendMessage',payload)
            _telegram_last_sent=time.monotonic()
            return
        except RateLimited as limited:
            _telegram_last_sent=time.monotonic()
            if attempt==2:raise RuntimeError('Telegram rate limit.') from None
            time.sleep(min(limited.retry_after,30))
    raise RuntimeError('Telegram rate limit.')


def topic_for(level):
    """What needs attention goes to lab-alerts; information goes to lab-info (20.3)."""
    return 'lab-info' if level=='info' else 'lab-alerts'


def container_address(name,port):
    """host:port of a container on the melSanKel network. None when it is not running there."""
    try:
        result=subprocess.run(['docker','inspect','--format',
            '{{with index .NetworkSettings.Networks "mlsk_lab"}}{{.IPAddress}}{{end}}',name],
            capture_output=True,text=True,timeout=10)
    except (OSError,subprocess.TimeoutExpired):
        return None
    address=result.stdout.strip()
    return address+':'+str(port) if result.returncode==0 and re.fullmatch(r'\d{1,3}(\.\d{1,3}){3}',address) else None


def ntfy_local_address():
    """host:port of the ntfy container, so that a message does not depend on Pi-hole, Nginx Proxy Manager or
    the certificate (N8)."""
    return container_address('mlsk-ntfy',80)


def _local_request(url,headers,data=None,method='GET'):
    """One plain HTTP request to the ntfy container; no proxy, no TLS, no DNS."""
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request=urllib.request.Request(url,data=data,headers=headers,method=method)
    try:
        with opener.open(request,timeout=10) as response:
            return response.status,response.read()
    except urllib.error.HTTPError as exc:
        return exc.code,b''


def default_link():
    """Where a tap on a message goes when the message has no page of its own: Uptime Kuma."""
    return 'https://kuma.'+load()['domain']['name']


def _ntfy_post(path,headers,data):
    """POST to ntfy; returns the HTTP status. The container address is used first, the public address (for example after
    the container address changed) second."""
    local=ntfy_local_address()
    if local:
        try:
            status,_=_local_request('http://'+local+path,headers,data,'POST')
            if status in (200,201,409):return status
        except (OSError,urllib.error.URLError):
            pass
    config=load()
    return pinned_https.request('https://ntfy.'+config['domain']['name']+path,config['network']['host_ip'],
        method='POST',data=data,headers=headers,timeout=20)[0]


def subscribe_ntfy():
    """Both topics on the account of the owner. ntfy keeps them on the server, so the browser shows them right after the
    sign-in and nobody has to add them by hand. A topic that is there already answers 409."""
    env=read_env(root()/'ntfy/.env')
    login=base64.b64encode((env['NTFY_ADMIN_USER']+':'+env['NTFY_ADMIN_PASSWORD']).encode()).decode()
    for topic in NTFY_TOPICS:
        body=json.dumps({'base_url':'https://ntfy.'+load()['domain']['name'],'topic':topic}).encode()
        if _ntfy_post('/v1/account/subscription',{'Authorization':'Basic '+login,'Content-Type':'application/json'},body) not in (200,201,409):
            raise RuntimeError('ntfy did not add the topic '+topic+' to the account.')


def send_ntfy(title,message,*,level='info',url=None,topic=None):
    """Publish as `publisher` with its access token."""
    env=read_env(root()/'ntfy/.env')
    token=env.get('NTFY_PUBLISHER_TOKEN','')
    if not token:raise RuntimeError('ntfy has no publisher token yet. Run: mlsk internal ntfy-init')
    style=_level(level);topic=topic or topic_for(level)
    headers={'Authorization':'Bearer '+token,'Title':title.encode('utf-8').decode('latin1'),
             'Priority':str(style['priority']),'Tags':style['tag']}
    headers['Click']=url or default_link()  # a tap always opens something: the page of the service, else Uptime Kuma (5.7)
    if _ntfy_post('/'+topic,headers,message.encode()) not in (200,201):raise RuntimeError('ntfy delivery failed.')


def ntfy_token_valid(stacks=None):
    """True when the publisher token is accepted by ntfy (N10: it must match auth.db after a restore)."""
    env=read_env((Path(stacks) if stacks else root())/'ntfy/.env')
    token=env.get('NTFY_PUBLISHER_TOKEN','');local=ntfy_local_address()
    if not token or not local:return False
    try:
        status,body=_local_request('http://'+local+'/v1/account',{'Authorization':'Bearer '+token})
        return status==200 and json.loads(body).get('username')==env.get('NTFY_PUBLISHER_USER')
    except (OSError,ValueError,urllib.error.URLError):
        return False


def notify(level,title,body,url=None,topic=None,strict=True,only=None,command=None):
    """Send one message to the chosen channels in the shared form (33.1, 33.2).

    level: critical, warning, recovery or info. `url` is only passed when it is
    specific (a service page). `command` is the Telegram command that deals with it
    (`/update vaultwarden`); a channel without buttons (ntfy) says it in the text (5.7).
    Returns {channel: SENT|FAILED|MUTED} (muted by `/mute`, 5.2). One failing
    channel never stops the other; failures are logged for the report.
    """
    style=_level(level)
    results={}
    import notify_history,notify_mute
    try:folder=root()
    except (OSError,KeyError,RuntimeError,ValueError):folder=None  # no saved setup (a test, a half-installed system): nothing to mute or record
    muted=bool(folder) and notify_mute.blocks(folder,level)
    for notifier in plugins.load('notifiers'):
        name=notifier.ID
        if not selected(channel(),name) or (only is not None and name!=only):continue
        if muted:
            results[name]='MUTED'
            notify_history.record(folder,level,name,'MUTED',title)
            continue
        text=body+'\nOn Telegram: '+command if command and getattr(notifier,'SHOWS_COMMAND',False) else body
        try:
            notifier.send(level,title,text,url,topic,style['silent'])
            results[name]='SENT'
        except (OSError,RuntimeError,ValueError,KeyError,urllib.error.URLError) as exc:
            results[name]='FAILED'
            _log_failure(name,exc)
        if folder:notify_history.record(folder,level,name,results[name],title)
    if strict and any(status=='FAILED' for status in results.values()):
        raise RuntimeError('Notification failed: '+', '.join(n for n,s in results.items() if s=='FAILED'))
    return results


def _log_failure(name,exc):
    """A failed channel is written down (without the message) so `report` shows it."""
    try:
        import events
        folder=events.clone_root()
        if folder is not None:
            events.append_event(folder,{'kind':'notify','channel':name,'result':'FAILED','error':type(exc).__name__})
    except Exception:  # logging must never turn a failed delivery into a crash
        pass


# Texts of the WUD notices (45.2). They are JavaScript template literals that WUD fills in; they stay
# in `wud/notifications.env` (single quotes), so Compose does not change them.
_WUD_CHANGE=('container.updateKind.localValue + " → " + container.updateKind.remoteValue'
             ' + " (" + (container.updateKind.semverDiff || container.updateKind.kind) + ")"')
# With the tag `latest` the tag says nothing: the two versions are what the images say about themselves, the same as in wud_api.
_WUD_DIGEST=('!container.image?.version || !container.result?.version ? "A new build, without a version number"'
             ' : container.image.version === container.result.version ? container.image.version + ", rebuilt"'
             ' : container.image.version + " → " + container.result.version'
             ' + (["major", "minor", "patch"].includes(container.updateKind.semverDiff) ? " (" + container.updateKind.semverDiff + ")" : "")')
_WUD_NAME='${container.displayName}'
_WUD_ROLLBACK={
    'ROLLBACKTITLE':'${status === "failed" ? "Rollback failed: " : "Rolled back: "}${name}',
    'ROLLBACKBODY':'${status === "failed" ? "The rollback failed at step " + (error_step || "unknown") + ": " + (error_message || "") : "Back on " + (oldImageRef || "the previous image") + ". Reason: " + (reason || "unknown") + "."}'}
_WUD_AVAILABLE={'SIMPLETITLE':'${container.updateKind.semverDiff === "major" ? "Major update available: " : "Update available: "}'+_WUD_NAME}


def _image_mode():
    return load().get('images',{}).get('mode','verified')


def wud_available_body(domain,telegram):
    """An update that is available, one thing per line: the versions, what a major one can need, and where to start it. `telegram`:
    the bot can start it too, and a tap on its command shows the buttons (5.7). WUD fills it in as a JavaScript template literal, so
    `\\n` is a new line; a real one is not possible in the file."""
    address='https://wud.'+domain
    change=_WUD_CHANGE if _image_mode()=='verified' else 'container.updateKind.kind !== "digest" ? '+_WUD_CHANGE+' : '+_WUD_DIGEST
    return ('${'+change+'}'
            '${container.updateKind.semverDiff === "major" ? "\\nIt can need something done by hand."'
            ' + (container.changelogUrl ? " Read first: " + container.changelogUrl : "") : ""}'
            +('\\nUpdate it in Telegram: /update\\nOr in the browser: ' if telegram else '\\nUpdate it in the browser: ')+address)


_WUD_UPDATED={'SUCCESSTITLE':'Updated: '+_WUD_NAME,'SUCCESSBODY':_WUD_NAME+' was updated and is running.'}
_WUD_FAILED={'FAILURETITLE':'Update failed: '+_WUD_NAME,'FAILUREBODY':'${error}'}
# WUD sends a rollback notice from EVERY notifier trigger, whatever its EVENTS say (checked in WUD 9.7.0): the fewer
# the triggers of a channel, the fewer the copies. Telegram has one trigger. ntfy has two: the one for lab-info also
# says "Rolled back" (a copy on the quiet topic), the one for lab-alerts is the notice that matters.
WUD_TEXTS={
    'ntfy':{'MEL':{**_WUD_AVAILABLE,**_WUD_UPDATED,**_WUD_ROLLBACK},
            'MELFAIL':{**_WUD_FAILED,**_WUD_ROLLBACK}},
    'telegram':{'MEL':{**_WUD_AVAILABLE,**_WUD_UPDATED,**_WUD_FAILED,**_WUD_ROLLBACK}},
}
# Which notices go where. Updates are information (lab-info); a failure needs attention (lab-alerts).
# THRESHOLD "all" lets minor, patch and major updates pass (for a notice of an available update WUD's "minor" would
# stop the major ones); a changed digest always passes a threshold. With pinned versions ONDIGEST=false keeps digests out of the
# notices (they are listed by `mlsk updates`). With the newest versions every update is a changed digest, so there it is `true`.
WUD_TRIGGERS={
    'ntfy':{
        'MEL':{'EVENTS':'available,success','THRESHOLD':'all','ONDIGEST':'false','topic':'lab-info','priority':2,'tags':'information_source'},
        'MELFAIL':{'EVENTS':'failure,rollback','topic':'lab-alerts','priority':4,'tags':'warning'},
    },
    'telegram':{
        'MEL':{'EVENTS':'available,success,failure,rollback','THRESHOLD':'all','ONDIGEST':'false'},
    },
}
# Triggers of earlier versions of this file; they would send the same notice a second time.
WUD_OBSOLETE={'ntfy':('MELMAJOR','MELOK'),'telegram':('MELMAJOR','MELOK','MELFAIL')}


def wud_trigger_values(kind):
    """Every setting of the notices for one channel (`ntfy` or `telegram`), keyed by the WUD variable name."""
    name=kind.upper();values={};domain=load()['domain']['name']
    if kind=='ntfy':
        token=read_env(root()/'ntfy/.env').get('NTFY_PUBLISHER_TOKEN','')
        if not token:raise RuntimeError('ntfy has no publisher token yet. Run: mlsk internal ntfy-init')
        click='https://wud.'+domain
    else:
        path=root()/'_lab/telegram.json'
        if not path.exists():raise RuntimeError('Telegram is not set up yet. Run: mlsk telegram setup')
        saved=json.loads(path.read_text())
    for trigger,spec in WUD_TRIGGERS[kind].items():
        prefix='WUD_TRIGGER_'+name+'_'+trigger+'_'
        values[prefix+'MODE']='simple'
        values[prefix+'ONCE']='true'
        for key in ('EVENTS','THRESHOLD','ONDIGEST'):
            if key in spec:values[prefix+key]='true' if key=='ONDIGEST' and _image_mode()=='latest' else spec[key]
        for key,text in WUD_TEXTS[kind][trigger].items():values[prefix+key]=text
        if 'available' in spec['EVENTS']:values[prefix+'SIMPLEBODY']=wud_available_body(domain,channel() in ('telegram','both'))
        if kind=='ntfy':
            # N8: over the Docker network, not through DNS and the proxy; the publisher token (N3).
            values.update({prefix+'URL':'http://ntfy',prefix+'TOPIC':spec['topic'],prefix+'AUTH_TOKEN':token,
                           prefix+'PRIORITY':str(spec['priority']),prefix+'TAGS':spec['tags'],prefix+'CLICK':click})
        else:
            values.update({prefix+'BOTTOKEN':saved['token'],prefix+'CHATID':str(saved['chat_id'])})
    return values


def configure_wud():
    """Notices of WUD for the selected channels. Values that were changed by hand stay; a channel that is no
    longer selected loses its settings."""
    path=root()/'wud/notifications.env'
    values=read_env(path) if path.exists() else {}
    for kind in ('ntfy','telegram'):
        if channel() not in (kind,'both'):
            prefix='WUD_TRIGGER_'+kind.upper()+'_'
            values={key:value for key,value in values.items() if not key.startswith(prefix)}
        else:
            for trigger in WUD_OBSOLETE[kind]:
                prefix='WUD_TRIGGER_'+kind.upper()+'_'+trigger+'_'
                values={key:value for key,value in values.items() if not key.startswith(prefix)}
            # Telegram may have been connected, or left out, since the text was written: then it is ours to change.
            ours=[wud_available_body(load()['domain']['name'],telegram) for telegram in (True,False)]
            for key,value in wud_trigger_values(kind).items():
                if key.endswith('_SIMPLEBODY') and values.get(key) in ours:values[key]=value
                values.setdefault(key,value)
    if path.exists() and read_env(path)==values:return
    with tempfile.TemporaryDirectory(prefix='.wud-notifications-',dir=path.parent) as temporary:
        candidate=Path(temporary)/'notifications.env'
        write_env(candidate,values,literal=True);file_owner.as_folder(candidate,path);os.replace(candidate,path)
    path.chmod(0o600)


def _docker_json(*args):
    result=subprocess.run(['docker',*args],capture_output=True,text=True,check=True,timeout=30)
    return json.loads(result.stdout)


def _effective_compose(app,user,project):
    """The services of an application. A user application may use overrides and the managed layer, so Compose resolves them."""
    folder=root()/app['slug']
    if user:
        import compose_files
        out=subprocess.run(['docker','compose','--project-name',project,*compose_files.arguments(folder,include_managed=True),
                            '--profile','*','config','--format','json'],capture_output=True,text=True,check=True,timeout=30).stdout
        return json.loads(out)
    import yaml
    return yaml.safe_load((folder/'compose.yaml').read_text())


def health_snapshot():
    result={}
    disk=shutil.disk_usage(root())
    free=disk.free/disk.total*100
    result['disk']=('critical' if free<5 else 'warning' if free<15 else 'ok',f'{free:.1f}% free')
    status_path=root()/'_lab/backup-result.json'
    import backup_settings
    try:
        chosen=backup_settings.selected(backup_settings.load(root()/'_lab/backup-settings.json'))
    except (OSError,RuntimeError):
        chosen=[]
    if chosen and status_path.exists():
        saved=json.loads(status_path.read_text())
        for name in chosen:
            last=saved.get('last_success',{}).get(name)
            label=backup_settings.LABELS[name]
            if last:
                age=time.time()-last
                result['backup-age-'+name]=('warning' if age>7*86400 else 'ok',f'The last verified backup on {label} was made {format_age(age)}')
            else:result['backup-age-'+name]=('warning',f'No verified backup time is recorded for {label}')
            result['backup-'+name]=('ok' if saved.get('targets',{}).get(name)=='VERIFIED' else 'warning',saved.get('targets',{}).get(name,'unknown'))
    try:
        raw=subprocess.run(['docker','ps','-aq','--filter','label=io.melsankel.managed=true'],capture_output=True,text=True,check=True,timeout=30).stdout.split()
        containers=_docker_json('inspect',*raw) if raw else []
        result['docker']=('ok','Docker is available')
        by_name={item['Name'].lstrip('/'):item for item in containers}
        apps=json.loads((root()/'_lab/apps.json').read_text())
        import app_intent,app_registry
        for app in apps:
            user=app_registry.is_user_app(app)
            if user:
                # Without a web address there is no monitor to say whether the application should run.
                active=app['deployment']=='deployed' and app_intent.wanted(root(),app['slug'])
            else:
                monitor=root()/'autokuma/monitors'/(app['slug']+'.json')
                active=app['always'] or (monitor.exists() and json.loads(monitor.read_text()).get('active',False))
            if not active:continue
            project=app_registry.project_name(app['slug']) if user else app['slug']
            # User Compose files need not specify container_name or the
            # melSanKel managed label used by core services. Reuse Docker's
            # Compose project/service labels instead of assuming names.
            project_containers=containers
            if user:
                ids=subprocess.run(
                    ['docker','ps','-aq','--filter',
                     'label=com.docker.compose.project='+project],
                    capture_output=True,text=True,check=True,timeout=30,
                ).stdout.split()
                project_containers=_docker_json('inspect',*ids) if ids else []
            compose=_effective_compose(app,user,project)
            for service_name,service in compose['services'].items():
                if service.get('profiles'):continue
                declared=service.get('container_name')
                name=declared or app['slug']+'/'+service_name
                if declared:
                    matches=[item for item in project_containers
                             if item.get('Name','').lstrip('/')==declared]
                    if not matches and declared in by_name:
                        matches=[by_name[declared]]
                else:
                    matches=[]
                    for item in project_containers:
                        labels=(item.get('Config',{}).get('Labels') or {})
                        if (labels.get('com.docker.compose.project')==project
                                and labels.get('com.docker.compose.service')==service_name):
                            matches.append(item)
                if not matches:
                    result['service-'+name]=('warning','container is missing')
                    continue
                states=[item['State'] for item in matches]
                healthy=all(state.get('Running') and
                            (state.get('Health') or {}).get('Status')!='unhealthy'
                            for state in states)
                description=(states[0].get('Status','unknown') if len(states)==1
                             else str(len(states))+' replicas: '+('healthy' if healthy else 'warning'))
                result['service-'+name]=('ok' if healthy else 'warning',description)
                result['restarts-'+name]=('counter',str(sum(item.get('RestartCount',0) for item in matches)))
    except (OSError,ValueError,subprocess.CalledProcessError,subprocess.TimeoutExpired):
        result['docker']=('warning','Docker is unavailable')
    cert_dir=root()/'nginx-proxy-manager/letsencrypt/live'
    certificates=sorted(cert_dir.glob('npm-*/fullchain.pem')) if cert_dir.exists() else []
    expiries=[]
    for certificate in certificates:
        output=subprocess.run(['openssl','x509','-in',str(certificate),'-noout','-enddate'],capture_output=True,text=True,timeout=10)
        if output.returncode==0:
            value=output.stdout.strip().split('=',1)[-1]
            expiry=dt.datetime.strptime(value,'%b %d %H:%M:%S %Y %Z').replace(tzinfo=dt.timezone.utc)
            expiries.append((expiry-dt.datetime.now(dt.timezone.utc)).total_seconds()/86400)
    if expiries:
        remaining=min(expiries)
        result['certificate']=('warning' if remaining<30 else 'ok',f'{remaining:.0f} days remaining')
    else:result['certificate']=('warning','certificate is missing or unreadable')
    return result
