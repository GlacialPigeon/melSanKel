#!/usr/bin/env python3
"""Local, interactive Bitwarden CLI sync for verified bootstrap credentials.

Master password and BW_SESSION are never written to disk or printed. Only
always-on application accounts are imported; not fake login placeholders.
"""
import itertools
import json
import os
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
import plugins
from setup_config import load as load_setup

CREDS = {m.ID: m.CREDENTIALS for m in plugins.load('services') if hasattr(m, 'CREDENTIALS')}

def cli(args, env, input_text=None, ok=True):
    proc=subprocess.run(['bw',*args],input=input_text,text=True,capture_output=True,env=env)
    if ok and proc.returncode:
        raise RuntimeError('Bitwarden CLI command failed: '+args[0]+'. Check login, certificate or connectivity.')
    return proc

def create(kind, data, env):
    raw=json.dumps(data,ensure_ascii=False)
    encoded=cli(['encode'],env,input_text=raw).stdout.strip()
    # bw supports stdin as in the documented: bw encode | bw create item
    return json.loads(cli(['create',kind],env,input_text=encoded+'\n').stdout)

def edit_item(item, env):
    encoded=cli(['encode'],env,input_text=json.dumps(item,ensure_ascii=False)).stdout.strip()
    cli(['edit','item',item['id']],env,input_text=encoded+'\n')

def entry_password(slug, e):
    user_key,pass_key,user_default=CREDS[slug]
    password=e.get(pass_key,'')
    if slug=='mailpit':
        if ':' not in password:return None
        user,password=password.split(':',1)
    else:user=e.get(user_key,'') if user_key else (catalogue.USER if user_default=='__MLSK_USER__' else user_default)
    if not password or not user:return None
    return user,password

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


def sync(root, apps, read_env):
    if os.geteuid()==0:raise SystemExit('Run Vaultwarden CLI as a regular user, WITHOUT sudo.')
    catalogue.configure(load_setup())
    if not shutil.which('bw'):
        print('  Bitwarden CLI is not installed. Continue installation:')
        command_block('bash install.sh continue')
        raise SystemExit(1)
    env=os.environ.copy()
    home=Path.home()/'.config/melsankel-bitwarden'
    home.mkdir(parents=True,exist_ok=True);home.chmod(0o700)
    env['BITWARDENCLI_APPDATA_DIR']=str(home)
    server='https://vault.'+catalogue.DOMAIN
    try:
        socket.getaddrinfo('vault.'+catalogue.DOMAIN,443)
        with urllib.request.urlopen(server+'/api/config',timeout=12,context=ssl.create_default_context()) as response:
            if response.status!=200:raise RuntimeError('Vaultwarden API is not ready.')
    except (OSError,ssl.SSLError,RuntimeError) as exc:
        raise SystemExit('Vaultwarden cannot be reached at '+server+' from this server. Check that the name resolves to this server, that Pi-hole is running and that the Let\'s Encrypt certificate is valid (mlsk doctor shows all three). Detail: '+str(exc)) from None
    try:
        blank_line()
        print('  melSanKel needs your Vaultwarden account to save the logins of the core services there.')
        print('  Your master password is used only for this sign-in and is not kept.')
        blank_line()
        env['BW_SESSION']=_sign_in(server,env)
        with Progress('Saving the logins') as progress:
            saved,changed=_save(root,apps,read_env,env,progress)
            progress.clear()
        if saved:
            status('','Saved in Vaultwarden, in the folder melSanKel:','success')
            print('    '+', '.join(saved))
        if changed:status('','Changed in Vaultwarden: '+', '.join(changed),'success')
        if not saved and not changed:
            status('','The logins of all services are in Vaultwarden already','success')
    finally:
        env.pop('BW_SESSION',None)
        # Do not invalidate unrelated CLI logins; this is isolated local config.
        cli(['lock'],env,ok=False)

PHONES='ntfy (phones)'

def _save(root, apps, read_env, env, progress):
    """Every login that is not in the folder melSanKel yet becomes an entry there. Returns the names of the new entries and of those
    with a new password. Only the password of the phones is ever changed: `mlsk ntfy-rotate` makes a new one."""
    cli(['sync'],env)
    folders=json.loads(cli(['list','folders'],env).stdout)
    folder=next((f for f in folders if f.get('name')=='melSanKel'),None)
    if not folder:folder=create('folder',{'name':'melSanKel'},env)
    existing=json.loads(cli(['list','items'],env).stdout)
    byname={x.get('name'):x for x in existing if x.get('folderId')==folder['id']}
    saved,changed=[],[]
    for a in apps:
        slug=a['slug']
        if slug not in catalogue.core_slugs():continue
        values=read_env(root/slug/'.env')
        if values.get('RPILAB_WEB_USER') and values.get('RPILAB_WEB_PASSWORD'):
            creds=(values['RPILAB_WEB_USER'],values['RPILAB_WEB_PASSWORD'])
        elif slug=='uptime-kuma':
            e=read_env(root/'autokuma/.env')
            creds=(e.get('AUTOKUMA__KUMA__USERNAME'),e.get('AUTOKUMA__KUMA__PASSWORD')) if e.get('AUTOKUMA__KUMA__USERNAME') and e.get('AUTOKUMA__KUMA__PASSWORD') else None
        elif slug in CREDS:
            creds=entry_password(slug,values)
        else:creds=None
        entries=[(a['name'],creds)] if creds else []
        # ntfy: phones sign in as `reader`, which can only read the two topics (20.3).
        if slug=='ntfy' and values.get('NTFY_READER_USER') and values.get('NTFY_READER_PASSWORD'):
            entries.append((a['name']+' (phones)',(values['NTFY_READER_USER'],values['NTFY_READER_PASSWORD'])))
        # ntfy bootstrap must actually exist; do not import placeholders.
        if slug=='ntfy' and not (root/'ntfy/data/cache/.admin-initialized').exists():continue
        for name,creds in entries:
            legacy_name='melSanKel - '+name
            old_item=byname.get(name) or byname.get(legacy_name)
            if old_item:
                # Keep the existing login and any user notes intact.
                updated=dict(old_item)
                updated['name']=name
                notes=updated.get('notes') or ''
                repo='https://github.com/GlacialPigeon/melSanKel'
                if repo not in notes:updated['notes']=notes.rstrip()+('\n' if notes.strip() else '')+repo
                if name==PHONES and (old_item.get('login') or {}).get('password')!=creds[1]:
                    updated['login']={**(old_item.get('login') or {}),'password':creds[1]};changed.append(name)
                if updated!=old_item:edit_item(updated,env)
                byname[name]=updated
                continue
            user,password=creds
            progress.note(name)
            item=json.loads(cli(['get','template','item'],env).stdout)
            login_template=json.loads(cli(['get','template','item.login'],env).stdout)
            login_template.update({'username':user,'password':password,'uris':[{'uri':a['url'],'match':1}] if a['url'] else []})
            item.update({'name':name,'type':1,'folderId':folder['id'],'login':login_template,'notes':'Created automatically by melSanKel. The password is also stored in the .env file of the service.\nhttps://github.com/GlacialPigeon/melSanKel'})
            create('item',item,env)
            saved.append(name)
    cli(['sync'],env)
    return saved,changed

