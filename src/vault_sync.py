#!/usr/bin/env python3
"""Local, interactive Bitwarden CLI sync for verified bootstrap credentials.

Master password and BW_SESSION are never written to disk or printed. Only
always-on application accounts are imported; not fake login placeholders.
"""
import base64
import contextlib
import itertools
import json
import os
import re
import shutil
import subprocess
import ssl
import socket
import sys
import urllib.request
from pathlib import Path
from interaction import Paused, ask, choice
from terminal_format import Progress, blank_line, command_block, status, web_address
from terminal_format import output as print
import catalogue
import certificates
import plugins
from setup_config import load as load_setup

SERVICES = {m.ID: m for m in plugins.load('services')}
FOLDER, REPOSITORY = 'melSanKel', 'https://github.com/GlacialPigeon/melSanKel'
PREFIX = 'melsankel-'  # in the external ID of our collections; everything else in the organization is left alone
CHANGED = {name for m in SERVICES.values() for name in getattr(m, 'CHANGED_LOGINS', ())}  # melSanKel makes new passwords for these

def cli(args, env, input_text=None, ok=True):
    proc=subprocess.run(['bw',*args],input=input_text,text=True,capture_output=True,env=env)
    if ok and proc.returncode:
        raise RuntimeError('Bitwarden CLI command failed: '+args[0]+'. Check login, certificate or connectivity.')
    return proc

def encoded(value):
    """The same as `bw encode`, without starting the CLI for it: that takes seconds on a small server, several times for every person (110)."""
    return base64.b64encode(json.dumps(value,ensure_ascii=False).encode()).decode()+'\n'

def create(kind, data, env):
    # bw supports stdin as in the documented: bw encode | bw create item
    return json.loads(cli(['create',kind],env,input_text=encoded(data)).stdout)

def edit_item(item, env):
    cli(['edit','item',item['id']],env,input_text=encoded(item))

def logins(slug, name, values, read_env, root):
    """[(entry name, (user, password))] of one service. The service file says how (src/services/)."""
    service=SERVICES.get(slug)
    if hasattr(service,'logins'):
        return service.logins(name,values,lambda other:read_env(root/other/'.env'),root)
    if not hasattr(service,'CREDENTIALS'):return []
    user_key,pass_key,user_default=service.CREDENTIALS
    user=values.get(user_key,'') if user_key else (catalogue.ADMIN if user_default=='__MLSK_ADMIN__' else user_default)
    password=values.get(pass_key,'')
    return [(name,(user,password))] if user and password else []

# The template of the Bitwarden CLI holds an example of a two-factor code, and older versions of melSanKel saved it in every login.
SAMPLE_CODE='JBSWY3DPEHPK3PXP'

def new_password(root, slug):
    """The mark of a service that starts from nothing: an older entry in Vaultwarden has the password of the one that was deleted."""
    return root/slug/'.new-password'

def not_saved(root, names) -> dict:
    """{service: since when} for every new password that is not in Vaultwarden yet. `names`: {identifier: name}."""
    found={}
    for mark in sorted(Path(root).glob('*/.new-password')):
        with contextlib.suppress(OSError):found[names.get(mark.parent.name,mark.parent.name)]=mark.stat().st_mtime
    return found

ATTEMPTS = 3  # then the way out is offered; Vaultwarden itself blocks an address after about ten


def _sign_in_failed(server, first, last):
    """Say what was refused. After several times also the way out: without an account the sign-in fails the same way as with a wrong
    password, and registration is already closed, so the first sign-in also says how to create the account."""
    if first:
        status('✗','Vaultwarden did not accept the sign-in. Check the email address and the master password, then try again.','error',file=sys.stderr)
    else:
        status('✗','The vault could not be unlocked. Check the master password, then try again.','error',file=sys.stderr)
    if not last:
        return
    if first:
        blank_line(file=sys.stderr)
        print('  If you have not created the account yet, allow new accounts first:',file=sys.stderr)
        blank_line(file=sys.stderr);command_block('sudo mlsk vault signups open 15',file=sys.stderr);blank_line(file=sys.stderr)
        print('  Then create it here and try again:',file=sys.stderr)
        web_address(server,file=sys.stderr)
    blank_line()
    print('  [1] Try again\n  [2] Not now\n')
    if choice(('1','2'),yes_no=True)=='1':return
    if os.environ.get('MLSK_PHASE'):raise Paused()
    raise SystemExit(1)


TWO_STEP = re.compile(r'two-?step|two-?factor|no provider selected|code is required',re.I)


def _with_code(email, env):
    """The account has two-step login: once more with the code of the moment."""
    code=ask('code from your authenticator app',check=lambda v:None if re.fullmatch(r'\d{6,8}',v.replace(' ','')) else 'the 6 digits are required.').replace(' ','')
    blank_line()
    with Progress('Signing in') as progress:
        login=cli(['login',email,'--passwordenv','BW_MASTER_PASSWORD','--method','0','--code',code,'--raw'],env,ok=False)
        progress.clear()
    return login


def _sign_in(server, env):
    """Ask for the account and open the vault. Returns the session; the master password does not leave this function."""
    entered=known=''  # `known`: this CLI has signed in with that address before, so what was refused is only the password
    try:
        for attempt in itertools.count(1):
            state=json.loads(cli(['status'],env).stdout)
            previous_email=state.get('userEmail','') if state.get('status')!='unauthenticated' else ''
            email=entered=known or ask('Vaultwarden email',default=entered or previous_email or None,
                              check=lambda v:None if '@' in v else 'an email address with @ is required.')
            # This CLI has its own app-data directory; a fresh install may have a
            # different account or server from a previous installation.
            server_changed=bool(state.get('serverUrl') and state['serverUrl'].rstrip('/')!=server)
            email_changed=bool(previous_email and email.casefold()!=previous_email.casefold())
            env['BW_MASTER_PASSWORD']=ask('Master password',secret=True,strip=False)
            blank_line()
            with Progress('Signing in') as progress:
                if state.get('status')!='unauthenticated' and (server_changed or email_changed):
                    cli(['logout'],env)
                    state=json.loads(cli(['status'],env).stdout)
                if state.get('status')=='unauthenticated':
                    cli(['config','server',server],env)
                first=state.get('status')=='unauthenticated'
                login=cli(['login',email,'--passwordenv','BW_MASTER_PASSWORD','--raw'] if first
                          else ['unlock','--passwordenv','BW_MASTER_PASSWORD','--raw'],env,ok=False)
                progress.clear()
            if login.returncode and first and TWO_STEP.search(login.stderr):login=_with_code(email,env)
            if login.returncode:
                known='' if first else email
                _sign_in_failed(server,first,attempt%ATTEMPTS==0)
                blank_line()
                continue
            session=login.stdout.strip()
            if not session:raise RuntimeError('Login did not return a session.')
            return session
    finally:
        env.pop('BW_MASTER_PASSWORD',None)


def _environment():
    """(the environment for the Bitwarden CLI, the address of Vaultwarden), or a sentence why it cannot be used now."""
    if os.geteuid()==0:raise SystemExit('Run Vaultwarden CLI as a regular user, WITHOUT sudo.')
    catalogue.configure(load_setup())
    if not shutil.which('bw'):
        print('  Bitwarden CLI is not installed. Continue installation:')
        command_block('bash install.sh continue')
        raise SystemExit(1)
    env={**os.environ,**certificates.node_environment(),'BW_NOINTERACTION':'true'}
    home=Path.home()/'.config/melsankel-bitwarden'
    home.mkdir(parents=True,exist_ok=True);home.chmod(0o700)
    env['BITWARDENCLI_APPDATA_DIR']=str(home)
    server='https://vault.'+catalogue.DOMAIN
    try:
        socket.getaddrinfo('vault.'+catalogue.DOMAIN,443)
        with urllib.request.urlopen(server+'/api/config',timeout=12,context=certificates.context()) as response:
            if response.status!=200:raise RuntimeError('Vaultwarden API is not ready.')
    except (OSError,ssl.SSLError,RuntimeError) as exc:
        raise SystemExit('Vaultwarden cannot be reached at '+server+' from this server. Check that the name resolves to this server, that Pi-hole is running and that the certificate is valid (mlsk doctor shows all three). Detail: '+str(exc)) from None
    return env,server

def _ask(env, server, *reason):
    blank_line()
    for text in reason:print('  '+text)
    print('  Your master password is used only for this sign-in and is not kept.')
    blank_line()
    return _sign_in(server,env)

def _lock(env):
    env.pop('BW_SESSION',None)
    # Do not invalidate unrelated CLI logins; this is isolated local config.
    cli(['lock'],env,ok=False)

@contextlib.contextmanager
def opened(*reason):
    """The environment for the Bitwarden CLI with an open vault. `reason`: what it is for, as sentences."""
    env,server=_environment()
    try:
        env['BW_SESSION']=_ask(env,server,*reason)
        yield env,server
    finally:_lock(env)


def sign_in(*reason) -> str:
    """Only the session, for `save_later`: the sign-in comes before something that cannot wait for it (130)."""
    return _ask(*_environment(),*reason)

def save_later(root, apps, read_env, session):
    """What `sync` does, in the session of `sign_in`."""
    env,_=_environment()
    env['BW_SESSION']=session
    try:_report(root,apps,read_env,env)
    finally:_lock(env)

def sync(root, apps, read_env):
    with opened('melSanKel needs your Vaultwarden account to save the logins of the core services there.') as (env,_):_report(root,apps,read_env,env)

def _report(root, apps, read_env, env):
    with Progress('Saving the logins') as progress:
        saved,changed=_save(root,apps,read_env,env,progress);shared=_server_collection(env)
        progress.clear()
    if saved:
        status('',f"Saved in Vaultwarden, in the {'collection Server' if shared else 'folder '+FOLDER}:",'success')
        print('    '+', '.join(saved))
    if changed:status('','Changed in Vaultwarden: '+', '.join(changed),'success')
    if not saved and not changed:
        status('','The logins of all services are in Vaultwarden already','success')

def save_changed(root, apps, read_env, env):
    """The same inside a session that is open already, without a word. Returns the names of the entries with a new password."""
    with Progress('Saving the new passwords') as progress:
        _,changed=_save(root,apps,read_env,env,progress)
        progress.clear()
    return changed

def _server_collection(env):
    """The collection that has the logins of the server since `mlsk people apply` (vault_people.keep_server_logins), or None."""
    found=json.loads(cli(['list','collections'],env).stdout or '[]')
    return next((item for item in found if item.get('externalId')==PREFIX+'server'),None)

def _save(root, apps, read_env, env, progress):
    """Every login that is not in the folder melSanKel yet becomes an entry there. Returns the names of the new entries and of those
    with a new password. A password is changed only when melSanKel made a new one (CHANGED_LOGINS, new_password), so what a person changed stays."""
    cli(['sync'],env)
    folders=json.loads(cli(['list','folders'],env).stdout)
    folder=next((f for f in folders if f.get('name')==FOLDER),None)
    if not folder:folder=create('folder',{'name':FOLDER},env)
    existing=json.loads(cli(['list','items'],env).stdout)
    shared=_server_collection(env)
    byname={x.get('name'):x for x in existing if x.get('folderId')==folder['id'] or shared and shared['id'] in (x.get('collectionIds') or [])}
    saved,changed=[],[]
    for a in apps:
        slug=a['slug']
        if slug not in catalogue.core_slugs():continue
        mark=new_password(root,slug);made=mark.exists()
        for name,creds in logins(slug,a['name'],read_env(root/slug/'.env'),read_env,root):
            legacy_name='melSanKel - '+name
            old_item=byname.get(name) or byname.get(legacy_name)
            if old_item:
                # Keep the existing login and any user notes intact.
                updated=dict(old_item)
                updated['name']=name
                notes=updated.get('notes') or ''
                if REPOSITORY not in notes:updated['notes']=notes.rstrip()+('\n' if notes.strip() else '')+REPOSITORY
                if (made or name in CHANGED) and (old_item.get('login') or {}).get('password')!=creds[1]:
                    updated['login']={**(old_item.get('login') or {}),'password':creds[1]};changed.append(name)
                if (updated.get('login') or {}).get('totp')==SAMPLE_CODE:updated['login']={**updated['login'],'totp':None}
                if updated!=old_item:edit_item(updated,env)
                byname[name]=updated
                continue
            user,password=creds
            progress.note(name)
            item=json.loads(cli(['get','template','item'],env).stdout)
            login_template=json.loads(cli(['get','template','item.login'],env).stdout)
            login_template.update({'username':user,'password':password,'totp':None,'uris':[{'uri':a['url'],'match':1}] if a['url'] else []})
            item.update({'name':name,'type':1,'folderId':folder['id'],'login':login_template,'notes':'Created automatically by melSanKel. The password is also stored in the .env file of the service.\n'+REPOSITORY})
            if shared:item.update({'organizationId':shared['organizationId'],'collectionIds':[shared['id']]})
            create('item',item,env)
            saved.append(name)
        mark.unlink(missing_ok=True)
    cli(['sync'],env)
    return saved,changed

