"""mlsk doctor."""
import datetime, os, shutil, subprocess, sys, time
from terminal_format import check_rows, color, columns, command_block as _commands, format_time, heading as _heading, status as _status, symbol
from terminal_format import output as print
import catalogue
import channels
import checks_wait
from catalogue import read_env
import notifications
import telegram_bot
import telegram_setup
import watch
import default_site
import docker_access
import vault_admin
import cli.registry as registry
import cli.base as base
import cli.proxy as proxy
import cli.services as services

# The order of the subjects with `--all`; the short form follows the order of the parts.
SUBJECTS=('System','Services','Checks','Access','Notifications','Files','DNS')

class Part:
    """One part of `mlsk doctor`: `rows` (state, name, detail, and the lines for `--all` when they are more than the detail) is
    everything it looked at; `title` is its subject there. When all of it is fine, the short form
    says so in one row: `name` and `good`; `more` are the lines below it, one value each. `reasons` (sentence, commands)
    replaces the rows of a problem when there is a better way to say it; `alerts` (state, title, what is wrong, what to do) does so
    for the rows named `Open alert`. `of_services`: it needs the services, which start one after the other."""
    of_services=False
    def __init__(self,title,rows=(),name='',good='',more=(),lines=(),reasons=(),alerts=()):
        self.title,self.rows,self.name,self.good,self.more=title,list(rows),name,good,list(more)
        self.lines,self.reasons,self.alerts=list(lines),list(reasons),list(alerts)
    def wrong(self):
        return [row for row in self.rows if row[0] not in ('OK','RUNNING','SKIPPED')]
    def show_wrong(self):
        """What is wrong, and what to do. Returns how many things are wrong."""
        wrong=self.wrong()
        for text,commands in self.reasons:
            _status('',text,'error');print();_commands(*commands);print()
        if not self.reasons:
            for state,name,detail,*_ in wrong:
                if not (self.alerts and name=='Open alert'):_status('',f'{name}: {detail}','warning' if state=='WARNING' else 'error')
        # What helps against several alerts is said once, below them.
        for number,(state,title,what,advice) in enumerate(self.alerts):
            _status('',title,'warning' if state=='WARNING' else 'error')
            if what:print('    '+what)
            if advice and advice not in [later[3] for later in self.alerts[number+1:number+2]]:
                print();print('    '+advice);print()
        return len(self.reasons) or len(wrong)

def _sections(parts):
    """Everything that was looked at and is fine, by subject, and at the end what was not checked."""
    found,skipped={subject:[] for subject in SUBJECTS},[]
    for part in parts:
        for state,name,detail,*lines in part.rows:
            row=(state!='SKIPPED',name,lines[0] if lines else (detail,))
            if state=='SKIPPED':skipped.append(row)
            elif state in ('OK','RUNNING'):found[part.title].append(row)
    return [*((title,rows) for title,rows in found.items() if rows),*([('Not checked',skipped)] if skipped else [])]

def doctor(everything=False):
    from terminal_format import Progress
    # First, and without a progress line: when the login of the proxy was changed, it is asked for here.
    proxy_part,access=_proxy_parts()
    with Progress('Checking the server') as progress:
        proxy_part.of_services=True
        if docker_access.session_is_older():
            parts=[_no_access_part(),_system_part(docker=False),_checks_part(),_messages_part(docker=False),proxy_part,access,_files_part(),_storage_part()]
        else:
            parts=[_system_part(),_services_part(),_checks_part(),_messages_part(),proxy_part,access,_files_part(),_dns_part(),_storage_part()]
            for part in (parts[1],parts[3],parts[7]):part.of_services=True
        progress.clear()
    _heading('melSanKel - DIAGNOSTICS')
    # What does not answer yet right after a start is no fault. What has nothing to do with the services is still said.
    starting=[part for part in parts if part.of_services and part.wrong()] if watch.just_started() else []
    if starting:
        _status('','The server has just started, some services need a moment.','info')
        print('    Run this again in a few minutes.')
        print()
    # What is wrong comes first.
    count=0
    for part in (part for part in parts if part.wrong() and part not in starting):
        count+=part.show_wrong()
        if part is proxy_part:
            print()
            for line in access.lines:print(line)
    attention='  1 thing needs attention.' if count==1 else f'  {count} things need attention.'
    if everything:
        check_rows(_sections(parts))
        if access.lines and (not proxy_part.wrong() or proxy_part in starting):
            _heading('IF THE PROXY DOES NOT WORK')
            for line in access.lines:print(line)
        if count:print();print(attention)
        return
    if count:print()
    rows=[]
    for part in parts:
        if part.good and not part.wrong():
            rows.append((color(symbol('success'),'green')+' '+part.name,part.good))
            rows+=[(' ',line) for line in part.more]
    columns(rows)
    print()
    if count or not starting:print(attention if count else '  Everything works.')
    print('  Every detail: mlsk doctor --all')

def _no_access_part():
    """This session cannot ask Docker: said once, with the way on, and the rest is only what was not checked."""
    return Part('Services',[('ERROR','Docker','no access'),*(('SKIPPED',name,'it needs Docker') for name in ('Services','ntfy','Pi-hole'))],
                reasons=[(docker_access.TEXT,docker_access.reconnect(catalogue.USER,catalogue.HOST))])

def _system_part(docker=True):
    import diagnose
    rows=[]
    if docker:
        try:
            r=subprocess.run(['docker','info','--format','{{.ServerVersion}}'],capture_output=True,text=True,timeout=15)
            state='OK' if r.returncode==0 else 'ERROR'
        except (FileNotFoundError,subprocess.TimeoutExpired):state='UNREACHABLE'
        rows=[(state,'Docker','running' if state=='OK' else 'does not answer')]
    used=['Docker'] if docker else []
    if any(way.ID=='tailscale' for way in catalogue.ACCESS):
        try:
            r=subprocess.run(['tailscale','status','--json'],capture_output=True,text=True,timeout=15)
            state,detail=diagnose.tailscale_summary(r.stdout) if r.returncode==0 else ('ERROR','tailscale did not answer')
        except (FileNotFoundError,subprocess.TimeoutExpired):state,detail='UNREACHABLE','tailscale is not installed or does not answer'
        rows.append((state,'Tailscale',detail,('running','the key does not expire') if detail.endswith('does not expire') else (detail,)))
        used.append('Tailscale')
    return Part('System',rows,'System',' and '.join(used)+(' are running' if len(used)>1 else ' is running') if used else '')

def _services_part():
    """The state with the health of every container: a service that runs but does not work is not fine."""
    import app_registry,final_summary
    apps=[a for a in base.apps() if a['always'] or (app_registry.is_user_app(a) and a['deployment']=='deployed')]
    try:states=final_summary.service_states(base.ROOT,apps)
    except (OSError,subprocess.CalledProcessError):states={app['slug']:'ERROR' for app in apps}
    return Part('Services',[(states[a['slug']],a['name'],states[a['slug']].lower()) for a in apps],'Services',f'all {len(apps)} are running',
                reasons=final_summary.service_reasons(base.ROOT,states,[a['slug'] for a in apps]))

def _checks_part():
    """When the checks last ran, what is open, and whether the disks report SMART (36.5)."""
    state=watch.load_state(base.ROOT)
    last=state.get('last_run')
    if not last:
        return Part('Checks',[('WARNING','Checks','they have not run yet; they start ten minutes after the installation')])
    now=time.time();minutes=(now-last)/60
    ago=watch.minutes_ago(minutes)
    rows=[('OK','Last run',ago) if minutes<=20 else ('OK','Last run',watch.BEFORE_RESTART) if watch.waits_after_boot(last,now) else ('OK','Last run',f'{ago}, {checks_wait.SAID}') if checks_wait.waiting(now) else ('WARNING','Checks',f'the last run was {ago}, they run every 5 minutes. Look at: systemctl status melsankel-watch.timer')]
    wrong=watch.open_alerts(state)
    rows+=[('WARNING' if kind=='warning' else 'ERROR','Open alert',detail or key) for key,kind,_,detail in wrong] or [('OK','Open alerts','none')]
    alerts=[('WARNING' if kind=='warning' else 'ERROR',watch.alert_heading(key,kind),*detail.partition('\n')[::2]) for key,kind,_,detail in wrong]
    results=state.get('trackers',{}).get('smart',{}).get('results',{})
    for device,result in sorted(results.items()):
        name='Disk health '+device
        if result.get('health') is None:
            note=result.get('note') or 'this disk does not report it'
            rows.append(('SKIPPED',name,note,tuple(note.split('. '))))
        elif result['health']=='PASSED' and not result.get('bad'):rows.append(('OK',name,'healthy'))
        else:rows.append(('WARNING',name,', '.join([result['health'].lower(),*result.get('bad',[])])))
    if not results:rows.append(('SKIPPED','Disk health','this disk does not report it'))
    return Part('Checks',rows,'Checks','no open alerts, last check '+ago,alerts=alerts)

def _messages_part(docker=True):
    rows,good=[],[]
    if not docker:pass
    elif channels.uses(notifications.channel(),'ntfy'):
        try:valid=notifications.ntfy_token_valid(base.ROOT)
        except (OSError,KeyError):valid=False
        rows.append(('OK','ntfy','accepts messages from melSanKel') if valid else ('ERROR','ntfy token','not accepted by ntfy; run: mlsk internal ntfy-init'))
        good.append('ntfy accepts messages')
    else:rows.append(('SKIPPED','ntfy','not used, you chose only Telegram'))
    values=telegram_bot.settings(base.ROOT)
    if values['enabled']:  # a bot that is off is not a fault
        running=telegram_setup.service_active()
        rows.append(('OK','Telegram bot','running',('running','actions are '+('on' if values['actions'] else 'off'))) if running else ('WARNING','Telegram bot','on, but the service does not run; try: sudo mlsk telegram bot enable'))
        good.append('the Telegram bot is running')
    return Part('Notifications',rows,'Notifications',good[0] if good else '',more=good[1:])

def _proxy_parts():
    """(the proxy and the certificate, who can get in and how to reach the proxy when it fails)"""
    label='Unknown addresses'
    try:
        client=proxy.Npm();client.authenticate(timeout=12,quiet=True)
        problems=default_site.problems(client.request,base.WILDCARD)
        found=proxy.certificate_end(client)
        rows=[]
        if found:
            expiry,days=found
            left='in 1 day' if days==1 else f'in {days} days' if days>=0 else 'it is no longer valid'
            when=f'expires {format_time(expiry)}, {left}'
            rows.append(('OK','Certificate',when,(base.WILDCARD,when)) if days>=30 else
                        ('WARNING' if days>=0 else 'ERROR','Certificate',f'{base.WILDCARD} {when}; look at: mlsk logs nginx-proxy-manager'))
        else:days=0;rows.append(('ERROR','Certificate',f'there is none for {base.WILDCARD}; get it with: bash install.sh continue'))
        rows.append(('WARNING',label,'; '.join(problems)+'; fix with: mlsk repair proxy') if problems else ('OK',label,'get a 404 page'))
    except proxy.NpmTwoStep:
        days=0;rows=[('WARNING','Nginx Proxy Manager','asks for a code at login, so melSanKel cannot add addresses; turn it off there: your name, Two-Factor Auth')]
    except (OSError,RuntimeError,ValueError,KeyError):
        days=0;rows=[('ERROR','Nginx Proxy Manager','does not answer, so the HTTPS addresses do not work')]
    lines=[]
    env=base.ROOT/'nginx-proxy-manager/.env'
    port=read_env(env).get('HOST_PORT','') if env.exists() else ''
    if port:
        lines=['  Open its admin page from your computer:','',
               f'    ssh -L 8181:127.0.0.1:{port} {catalogue.USER}@{catalogue.HOST}','',
               '  Then open in the browser:','','    http://127.0.0.1:8181']
    window=vault_admin.read_window(base.ROOT)
    vault=base.ROOT/'vaultwarden/.env'
    open_=(read_env(vault).get('SIGNUPS_ALLOWED') if vault.exists() else '')=='true'
    when=datetime.datetime.fromtimestamp(window).strftime('%H:%M') if window else ''
    accounts=('WARNING','Vaultwarden','new accounts are allowed'+(' until '+when if when else '')+'; close with: mlsk vault signups close') if open_ else ('OK','Vaultwarden','new accounts are closed')
    return Part('Access',rows,'Proxy',f'works, the certificate is valid for {days} days'),Part('Access',[accounts],lines=lines)

def _files_part():
    import app_registry,diagnose
    slugs=[a['slug'] for a in app_registry.core_apps(base.apps())]
    problems=diagnose.ownership_problems(base.ROOT,slugs)
    # What this user cannot read is said once, with the service that it stops; the command repairs all files.
    closed=[item for item in problems if not os.access(item[0],os.R_OK)]
    problems=[item for item in problems if item not in closed]
    files=('WARNING' if problems else 'OK','Compose files',', '.join(str(path.relative_to(base.ROOT)) for path,_,_,_ in problems)+'; fix with: sudo mlsk repair files' if problems else 'right owner and permissions')
    loose=diagnose.unpinned_images(base.ROOT,slugs)
    if services.image_mode()=='latest':digests=('SKIPPED','Image digests','not used, the newest versions were chosen')
    elif loose:digests=('WARNING','Image digests',', '.join(sorted({path.parent.name+' ('+image+')' for path,image in loose}))+'; fix with: sudo mlsk repair files')
    else:digests=('OK','Image digests','every image is pinned')
    if closed and not problems:files=('SKIPPED','Compose files','some cannot be read without sudo')
    return Part('Files',[files,digests],'Files','' if closed else 'in order')

def _dns_part():
    blocked=_pihole_blocked()
    if blocked is None:return Part('DNS',[('ERROR','Pi-hole','does not answer')])
    if not blocked:return Part('DNS',[('OK','Blocked names','none in the last 24 hours')],'DNS','Pi-hole blocked nothing in the last 24 hours')
    return Part('DNS',[('OK','Blocked names','',('blocked most in the last 24 hours:',*(f'{domain}, {count} times' for domain,count in blocked)))],
                'DNS','Pi-hole works. If an app cannot connect, look here.',more=['Blocked most in the last 24 hours:',*(domain for domain,_ in blocked)])

def _storage_part():
    free=f'{shutil.disk_usage(base.ROOT).free/1024**3:.1f} GiB free'
    return Part('System',[('OK','Storage',free)],'Storage',free)

def _pihole_blocked():
    """The most blocked domains of the last day, read from the Pi-hole database (the shell of pihole-FTL, read only)."""
    import diagnose
    try:
        r=base.compose('pihole','exec','-T','app','pihole-FTL','sqlite3','-readonly','-separator','|','/etc/pihole/pihole-FTL.db',diagnose.BLOCKED_SQL,
                  capture_output=True,text=True,timeout=60)
    except (OSError,subprocess.CalledProcessError,subprocess.TimeoutExpired):return None
    return diagnose.blocked_domains(r.stdout)

def _setup_selftest(q):
    q.add_argument('--notify', action='store_true')
    q.add_argument('--all', action='store_true')

def _setup_report(q):
    q.add_argument('--full', action='store_true')
    q.add_argument('--redact-identifiers', action='store_true')

@registry.command('selftest', docker=True, setup=_setup_selftest, runtime=False, rows=[('GET STARTED', 30, 'mlsk selftest [--all] [--notify]', 'Test everything from the outside: DNS, HTTPS, your applications, backup, Tailscale and more (--all: every check with its answer, --notify: also a message of every level)')])
@registry.command('report', setup=_setup_report, runtime=False, rows=[('GET STARTED', 40, 'mlsk report', 'Save a diagnostic report to share')])
def _run_selftest(a):
    extra=[f'--{name.replace("_","-")}' for name in ('notify','all','full','redact_identifiers') if getattr(a,name,False)]
    if a.cmd=='selftest':
        import selftest
        sys.exit(selftest.main(extra))
    import report
    sys.exit(report.main(extra))

def _setup_doctor(q):
    q.add_argument('--all', action='store_true')

@registry.command('doctor',also=('fix','check'),setup=_setup_doctor, rows=[('GET STARTED', 20, 'mlsk doctor [--all]', 'Find out why something does not work: services, Tailscale, ntfy, certificate, files, blocked names, storage (--all: every detail)')])
def _run_doctor(a):
    doctor(a.all)
