"""What's Up Docker: the waiting updates (45.2, 45.3).

WUD finds the updates; `mlsk updates` lists them with the kind of each one (major, minor, patch or digest), read
from the WUD API. The kind comes from WUD and is not guessed here. Updates are started by the person in the WUD
web interface (button RUN); nothing is updated by melSanKel."""
from __future__ import annotations
import base64
import re
import json
import urllib.error
import urllib.request
from pathlib import Path

PORT=3000
KINDS=('major','minor','patch','prerelease','digest')
REBUILT='rebuilt'
NO_VERSION='a new build, without a version number'


class WudError(RuntimeError):
    """A readable reason why the list could not be read."""


def kind_of(container):
    """major, minor, patch, prerelease or digest; `tag` when WUD cannot tell how big the change is."""
    update=container.get('updateKind') or {}
    diff=update.get('semverDiff')
    if update.get('kind')=='digest':return diff if diff in KINDS else 'digest'
    return diff if diff in KINDS else 'tag'


def _versions(item,tag):
    """(current, new) of an image whose tag stays the same, as with `latest`: the version is what the image says about itself.
    Without it only a tag that is a version tells it (then the same version was built again)."""
    current=str((item.get('image') or {}).get('version') or '');new=str((item.get('result') or {}).get('version') or '')
    if current and new:return current,REBUILT if current==new else new
    if re.match(r'v?\d+\.\d',tag):return tag,REBUILT
    return current or tag,NO_VERSION


def change(row):
    """`1.35.2 → 1.36.0 (minor)`, `1.35.2, rebuilt` or `a new build, without a version number`."""
    if row['new']==REBUILT:return row['current']+', '+REBUILT
    if row['new']==NO_VERSION:return NO_VERSION
    return row['current']+' → '+row['new']+('' if row['kind']=='digest' else ' ('+row['kind']+')')


def rows(containers):
    """The containers that have an update waiting, as plain rows, sorted by app name."""
    result=[]
    for item in containers:
        if not item.get('updateAvailable') or item.get('error'):continue
        update=item.get('updateKind') or {}
        kind=kind_of(item);tag=((item.get('image') or {}).get('tag') or {}).get('value','')
        if update.get('kind')=='digest':current,new=_versions(item,tag)
        else:current,new=update.get('localValue') or tag,update.get('remoteValue') or ((item.get('result') or {}).get('tag') or '')
        result.append({'app':item.get('displayName') or item.get('name',''),'container':item.get('name',''),'id':item.get('id',''),
                       'current':str(current),'new':str(new),'kind':kind,'link':item.get('changelogUrl') or ''})
    return sorted(result,key=lambda row:row['app'].lower())


def fetch(address,user,password,opener=None,path='containers'):
    """GET /api/<path> with HTTP Basic (the administrator of WUD). The password is never shown."""
    token=base64.b64encode((user+':'+password).encode()).decode()
    request=urllib.request.Request('http://'+address+'/api/'+path,headers={'Authorization':'Basic '+token})
    opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request,timeout=20) as response:
            data=json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code==401:raise WudError('What\'s Up Docker did not accept the login saved in wud/.env.') from None
        raise WudError('What\'s Up Docker answered with HTTP '+str(exc.code)+'.') from None
    except (OSError,urllib.error.URLError,ValueError) as exc:
        raise WudError('What\'s Up Docker could not be read ('+type(exc).__name__+').') from None
    if not isinstance(data,list):raise WudError('What\'s Up Docker gave an unexpected answer.')
    return data


def get_json(address,user,password,path,opener=None):
    """GET /api/<path> that answers one object (for example `app`)."""
    token=base64.b64encode((user+':'+password).encode()).decode()
    request=urllib.request.Request('http://'+address+'/api/'+path,headers={'Authorization':'Basic '+token})
    opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request,timeout=20) as response:
            data=json.load(response)
    except (OSError,urllib.error.URLError,ValueError) as exc:
        raise WudError('What\'s Up Docker could not be read ('+type(exc).__name__+').') from None
    if not isinstance(data,dict):raise WudError('What\'s Up Docker gave an unexpected answer.')
    return data


def app_version(address,user,password,opener=None):
    """The version of What's Up Docker itself, or None when it does not answer."""
    try:return str(get_json(address,user,password,'app',opener).get('version') or '') or None
    except WudError:return None


def run_update(address,user,password,container_id,opener=None):
    """Start the update of one container with the trigger of melSanKel (`dockercompose.mel`), like the button RUN."""
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',container_id or ''):raise WudError('The container has no usable id.')
    token=base64.b64encode((user+':'+password).encode()).decode()
    request=urllib.request.Request('http://'+address+'/api/containers/'+container_id+'/triggers/dockercompose/mel',data=b'{}',method='POST',
                                   headers={'Authorization':'Basic '+token,'Content-Type':'application/json'})
    opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request,timeout=900):pass
    except urllib.error.HTTPError as exc:
        raise WudError('What\'s Up Docker refused the update (HTTP '+str(exc.code)+').') from None
    except (OSError,urllib.error.URLError) as exc:
        raise WudError('What\'s Up Docker could not start the update ('+type(exc).__name__+').') from None


def check_now(address,user,password,opener=None):
    """Ask WUD to look for new versions now (`/check_updates`): POST /api/containers/watch, the same as the refresh in its page.
    The call answers when the check is done. Its path comes from the WUD source; it is confirmed on a device (phase 8)."""
    token=base64.b64encode((user+':'+password).encode()).decode()
    request=urllib.request.Request('http://'+address+'/api/containers/watch',data=b'{}',method='POST',
                                   headers={'Authorization':'Basic '+token,'Content-Type':'application/json'})
    opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request,timeout=300):pass
    except urllib.error.HTTPError as exc:
        raise WudError('What\'s Up Docker refused to check now (HTTP '+str(exc.code)+').') from None
    except (OSError,urllib.error.URLError) as exc:
        raise WudError('What\'s Up Docker could not check now ('+type(exc).__name__+').') from None


def table(items):
    """Text lines of the list; empty list gives the one-line answer."""
    if not items:return ['  No updates are waiting.']
    names=('App','Current','New','Kind')
    cells=[(r['app'],r['current'],r['new'],'' if r['kind']=='digest' else r['kind']) for r in items]
    widths=[max(len(names[i]),*(len(c[i]) for c in cells)) for i in range(4)]
    lines=['  '+'  '.join(names[i].ljust(widths[i]) for i in range(4)).rstrip()]
    lines+=['  '+'  '.join(c[i].ljust(widths[i]) for i in range(4)).rstrip() for c in cells]
    return lines


def expected_triggers(channel):
    """The trigger ids that WUD has to show for the selected channel (names are lower case)."""
    import notifications
    ids=['dockercompose.mel']
    for kind in (('ntfy',) if channel=='ntfy' else ('telegram',) if channel=='telegram' else ('ntfy','telegram')):
        ids+=[kind+'.'+name.lower() for name in notifications.WUD_TRIGGERS[kind]]
    return ids


def state(stacks):
    """Ids of the triggers that WUD runs, read with the saved login. Raises WudError with the reason."""
    from catalogue import read_env
    import notifications
    try:
        values=read_env(Path(stacks)/'wud/.env')
    except OSError:
        raise WudError("What's Up Docker is not set up yet.") from None
    address=notifications.container_address('mlsk-wud',PORT)
    if not address:raise WudError("What's Up Docker is not running.")
    items=fetch(address,values.get('WUD_AUTH_ADMIN_USER',''),values.get('WUD_AUTH_ADMIN_PASSWORD',''),path='triggers')
    return sorted({str(item.get('id','')).lower() for item in items})
