"""Compact installer result from saved choices and observed service state."""
import json
import subprocess
import sys
from pathlib import Path
import plugins
import access
import channels
from setup_config import load, provider_of
from phase_state import is_done
from terminal_format import Progress, blank_line, color as _color, columns, command_block, heading as _heading, status as _status, web_address
from terminal_format import output as print
import compose_files
import backup_settings


def _user_service_state(root, app):
    """The state of an App Manager application: its containers are found by the Compose project, not by a fixed name."""
    import app_registry
    base=['docker','compose','--project-name',app_registry.project_name(app['slug']),
          *compose_files.arguments(root/app['slug'],include_managed=True)]
    try:
        model=json.loads(subprocess.run([*base,'config','--format','json'],capture_output=True,text=True,check=True).stdout)
        expected={name for name,value in model['services'].items() if not value.get('profiles')}
        listed=subprocess.run([*base,'ps','--all','--format','json'],capture_output=True,text=True,check=True).stdout.strip()
        rows=json.loads(listed) if listed.startswith('[') else [json.loads(line) for line in listed.splitlines() if line.strip()]
        found={}
        for row in rows:found.setdefault(row.get('Service'),[]).append(row)
        if not expected or any(not any(item.get('State')=='running' for item in found.get(name,[])) for name in expected):return 'STOPPED'
        health={item.get('Health','') for name in expected for item in found[name]}
        if 'unhealthy' in health:return 'UNHEALTHY'
        if 'starting' in health:return 'NOT READY'
        return 'RUNNING'
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError):return 'ERROR'


def service_state(root, app, live):
    """Observe every enabled service, including databases, rather than only its web container."""
    import app_registry
    if app_registry.is_user_app(app):return _user_service_state(root,app)
    try:
        result=subprocess.run(['docker','compose',*compose_files.arguments(root/app['slug']),
                               'config','--format','json'],capture_output=True,text=True,check=True)
        model=json.loads(result.stdout)
        names=[value.get('container_name','mlsk-'+app['slug']+('' if name=='app' else '-'+name))
               for name,value in model['services'].items() if not value.get('profiles')]
        if not names or not set(names).issubset(live):return 'STOPPED'
        inspected=subprocess.run(['docker','inspect',*names],capture_output=True,text=True,check=True)
        states=[value['State'] for value in json.loads(inspected.stdout)]
        if len(states)!=len(names) or any(not state.get('Running') for state in states):return 'STOPPED'
        if any(state.get('Health',{}).get('Status')=='unhealthy' for state in states):return 'UNHEALTHY'
        if any(state.get('Health',{}).get('Status')=='starting' for state in states):return 'NOT READY'
        return 'RUNNING'
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError):return 'ERROR'


def service_states(root, apps, live=None):
    """{slug: state}. Several at a time: every answer waits for two Docker commands, which take long on a small device."""
    from concurrent.futures import ThreadPoolExecutor
    if live is None:
        live=set(subprocess.run(['docker','ps','--format','{{.Names}}'],text=True,capture_output=True,check=True).stdout.splitlines())
    with ThreadPoolExecutor(4) as pool:
        return dict(zip([app['slug'] for app in apps],pool.map(lambda app:service_state(root,app,live),apps)))


def service_reasons(root,states,slugs):
    """[(what is wrong and what to do, commands)] for these services that do not run, together when the way on is the same."""
    from app_registry import names
    from diagnose import settings_closed
    known=names(root)
    reasons=[]
    for state,one,many,verb in (
            ('STOPPED','is not running. Start it:','are not running. Start them:','start'),
            ('NOT READY','is still starting. Wait for it:','are still starting. Wait for them:','start'),
            ('UNHEALTHY','does not work correctly. Restart it:','do not work correctly. Restart them:','restart')):
        found=[slug for slug in slugs if states[slug]==state]
        if found:
            title=[known.get(slug,slug) for slug in found]
            text=title[0]+' '+one if len(found)==1 else ', '.join(title[:-1])+' and '+title[-1]+' '+many
            reasons.append((text,[f'mlsk {verb} {slug}' for slug in found]))
    closed=[slug for slug in slugs if states[slug]=='ERROR' and settings_closed(root,slug)]
    if closed:
        title=[known.get(slug,slug) for slug in closed]
        spoken=title[0] if len(title)==1 else ', '.join(title[:-1])+' and '+title[-1]
        reasons.append((f'The settings of {spoken} cannot be read without sudo. Repair them:',['sudo mlsk repair files']))
    for slug in slugs:
        if states[slug] not in ('RUNNING','STOPPED','NOT READY','UNHEALTHY') and slug not in closed:
            reasons.append((f'Docker does not say whether {known.get(slug,slug)} is running. Look at its log:',[f'mlsk logs {slug}']))
    return reasons


TARGET_LABELS={'local':'Local',**{m.ID:m.SHORT_LABEL for m in plugins.load('backup_targets')}}
TIMER_LABELS={'backup-timer':'scheduled backup','watch-timer':'host checks'}


def attention_reasons(apps, states, saved, settings, timer_done):
    """The four conditions of INSTALLATION COMPLETE: which one is not met, and what to do.

    Returns (message, commands) pairs, empty when everything is in order. Each
    command is one the user can run today.
    """
    names={app['slug']:app['name'] for app in apps}
    reasons=[]
    stopped=[f"{names.get(slug,slug)} ({state})" for slug,state in states.items() if state!='RUNNING']
    if stopped:
        reasons.append(('Services not running: '+', '.join(stopped),['mlsk doctor']))
    failed=list(saved.get('restart_failures') or [])
    if failed:
        reasons.append(('Services that did not restart after the backup: '+', '.join(names.get(slug,slug) for slug in failed),
                        [f'mlsk start {slug}' for slug in failed]))
    unverified=[TARGET_LABELS.get(name,name) for name in backup_settings.selected(settings)
                if saved.get('targets',{}).get(name)!='VERIFIED']
    if unverified:
        reasons.append(('Backup destinations not verified: '+', '.join(unverified),
                        ['mlsk backup configure','sudo mlsk backup now']))
    inactive=[label for name,label in TIMER_LABELS.items() if not timer_done(name) and not (name=='backup-timer' and not backup_settings.selected(settings))]
    if inactive:
        reasons.append(('Scheduled checks not active: '+', '.join(inactive),['bash install.sh continue']))
    return reasons


def pihole_upstream(root):
    """The upstream DNS servers Pi-hole asks (C13), read from its settings."""
    try:
        from catalogue import read_env
        value=read_env(Path(root)/'pihole/.env').get('FTLCONF_dns_upstreams','')
    except OSError:
        value=''
    return value or '9.9.9.9;149.112.112.112'


def checked(apps,states,saved,settings,timer_done,sleep_warning=None):
    """What step 10 looked at: (text, kind) lines. What is not in order is left to attention_reasons."""
    lines=[]
    if all(states[app['slug']]=='RUNNING' for app in apps):
        lines.append((f'All {len(apps)} services are running','success'))
    chosen=backup_settings.selected(settings)
    if not chosen:
        lines.append(('Backups are not set up. Without a backup your data cannot be restored if this server fails. '
                      'Set them up with: mlsk backup configure','warning'))
    elif all(saved.get('targets',{}).get(name)=='VERIFIED' for name in chosen) and timer_done('backup-timer'):
        lines.append(('The backups are verified and run '+backup_settings.when(settings['schedule']),'success'))
    if sleep_warning:
        lines.append((sleep_warning,'warning'))
    return lines


def _commands(*commands,indent='    '):
    blank_line()
    command_block(*commands,indent=indent)
    blank_line()


def next_steps(cfg,start_page,bot,report=None):
    """After the installation: one short section for every topic, only for what was chosen. `bot`: telegram_bot.settings.
    `report`: the name of the file with the changes, when it is there.
    Details that nobody needs at this moment are in the README and in `mlsk help`."""
    channel=cfg.get('notifications',{}).get('channel','ntfy')
    print('  Open the start page. It has a link to every service:')
    web_address(start_page.rstrip('/'))
    print('  Everybody in your network can open Homepage, there is no login.')
    print('  Keep guests on a Wi-Fi of their own.')
    blank_line()
    if access.uses(cfg,'cloudflare'):
        way=plugins.get('access_ways','cloudflare')
        way.reach(way.open_names(),'. With Tailscale they open everywhere' if access.uses(cfg,'tailscale') else '')
        blank_line()
    print('  Your logins are in Vaultwarden, in the folder melSanKel.')
    print('  Turn on two-step login there: Settings > Security > Two-step login')
    _heading('PHONES')
    tailscale,local=access.uses(cfg,'tailscale'),hasattr(provider_of(cfg),'ONLY_PIHOLE')
    if tailscale:print('  At home a phone '+('needs the certificate and the DNS of this server.' if local else 'reaches your services by itself.')+' Away from home it needs Tailscale.')
    else:print('  A phone in your network '+('needs the certificate and the DNS of this server.' if local else 'reaches your services by itself.'))
    _commands('bash install.sh phones')
    _heading('YOUR OWN APPS')
    print('  melSanKel starts the app and gives it an address and monitoring.')
    _commands('sudo mlsk app wizard')
    if not local:  # there it is a must, and done in step 5
        _heading('AD BLOCKING')
        print('  Pi-hole can block ads on every device at home.')
        print(f"  In your router, set the DNS server to {cfg['network']['host_ip']}.")
        print('  Your services work without this too.')
    _heading('OTHER PEOPLE')
    print('  To let someone else use your services:')
    blank_line()
    if tailscale:print('  1. Invite the person in the Tailscale admin console, page Users.')
    print(('  2. ' if tailscale else '  ')+'Add them to the list, melSanKel makes their accounts:')
    _commands('mlsk people',indent=' '*(7 if tailscale else 4))
    rows=[('sudo mlsk telegram bot enable','answers, for example to /status','enabled'),
          ('sudo mlsk telegram bot actions enable','stop, restart or update a service','actions'),
          ('sudo mlsk telegram bot danger enable','reboot the server, update everything','danger')]
    rows=[(_color(command,'cyan'),text) for command,text,name in rows if not bot[name]]
    if channels.uses(channel,'telegram') and rows:
        _heading('TELEGRAM BOT')
        print('  Your bot can also answer and do things.')
        print('  Turn on only what you need, from the top down:')
        blank_line()
        columns(rows,indent='    ')
        blank_line()
        print('  Before it changes anything, the bot asks you to confirm.')
    _heading('COMMANDS')
    columns([('mlsk status','The state of the server on one page'),('mlsk list','Your services and their addresses'),
             ('mlsk doctor','Finds out why something does not work'),
             ('mlsk updates','Shows which services have an update'),('mlsk help','All commands')])
    if report:
        blank_line();print('  Everything that was changed on this server is in a text file. Read it with:')
        _commands(f'cat ~/{report}')


def _sleep_warning():
    import host_checks
    try:found=host_checks.desktop_sleep_warning(host_checks._run)
    except (OSError,ValueError):return None
    return found and found+' '+host_checks.SLEEP_ADVICE


def main():
    """Exit code 1 when something is not in order: then only that is shown, and the installer says how to continue."""
    cfg=load()
    root=Path(cfg['paths']['stacks_dir'])
    apps=json.loads((root/'_lab/apps.json').read_text())
    displayed=[app for app in apps if app['always']]
    with Progress('Checking the services') as progress:
        states=service_states(root,displayed)
        progress.clear()
    settings=backup_settings.load(root/'_lab/backup-settings.json')
    path=root/'_lab/backup-result.json'
    saved=json.loads(path.read_text()) if path.exists() else {}
    reasons=attention_reasons(displayed,states,saved,settings,is_done)
    for text,kind in checked(displayed,states,saved,settings,is_done,_sleep_warning()):
        _status('',text,kind)
    _heading('melSanKel - INSTALLATION NEEDS ATTENTION' if reasons else 'melSanKel - INSTALLATION COMPLETE')
    if reasons:
        for message,commands in reasons:
            _status('',message,'warning')
            _commands(*commands)
        return 1
    import changes_report, history, release, telegram_bot
    history.installed(root,release.VERSION)
    next_steps(cfg,next(app['url'] for app in apps if app['slug']=='homepage'),telegram_bot.settings(root),
               changes_report.NAME if (Path.home()/changes_report.NAME).is_file() else None)
    return 0


if __name__=='__main__':sys.exit(main())
