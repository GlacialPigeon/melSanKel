"""Start, stop, restart and inspect the services; first start of the core."""
import argparse, json, os, shutil, socket, subprocess, sys, time
from pathlib import Path
from terminal_format import color_container_status, columns, heading as _heading, status as _status, table as _table
from terminal_format import output as print, web_address
import catalogue
from catalogue import read_env
from setup_config import load as load_setup
import uninstall as uninstall_module
import cleanup
import devices
import backup_manager
import boot
import history
import notifications
import plugins
import redact
import service_log
import wud_api
import beszel_api
import homepage_sync
import cli.registry as registry
import cli.base as base
import cli.kuma as kuma
import cli.proxy as proxy

def pin_restored_images(slug):
    path=base.ROOT/'_lab/restored-images.json'
    if not path.exists():return
    import yaml,app_registry
    images=json.loads(path.read_text())
    user=app_registry.is_user_app(base.app(slug))
    # The managed layer of a user application comes last and carries the image, so the exact image of the backup goes there.
    override=base.ROOT/slug/('compose.melsankel.yaml' if user else 'compose.restore.yaml')
    if user and not override.exists():return
    model=yaml.safe_load(override.read_text()) if override.exists() else {'services':{}}
    changed=False
    for name,image in images.items():
        app_name,service=name.split('/',1)
        if app_name==slug and model.setdefault('services',{}).setdefault(service,{}).get('image')!=image:
            model['services'][service]['image']=image;changed=True
    if changed:
        temp=override.with_suffix('.yaml.tmp');temp.write_text(yaml.safe_dump(model,sort_keys=False));temp.chmod(0o640 if not user else 0o600);temp.replace(override)

def ensure_images(slug,profiles=()):
    """Pull only absent or wrong-platform images for services being started."""
    result=base.compose(slug,'config','--format','json',capture_output=True,text=True)
    model=json.loads(result.stdout)
    selected=[]
    restored_path=base.ROOT/'_lab/restored-images.json'
    restored=json.loads(restored_path.read_text()) if restored_path.exists() else {}
    env_file=base.ROOT/slug/'.env'
    saved=read_env(env_file).get('COMPOSE_PROFILES','') if env_file.exists() else ''
    active=set(profiles)|{name for name in saved.split(',') if name}
    for service_name,service in model.get('services',{}).items():
        declared=set(service.get('profiles',[]))
        if declared and not declared.intersection(active):continue
        image=restored.get(slug+'/'+service_name,service.get('image'))
        if image and image not in selected:selected.append(image)
    for image in selected:
        check=subprocess.run(['docker','image','inspect','--format','{{.Os}}/{{.Architecture}}',image],capture_output=True,text=True)
        if check.returncode or check.stdout.strip()!=catalogue.PLATFORM:
            base.task(['docker','pull','--platform',catalogue.PLATFORM,image],'Downloading '+image.split('@')[0],'Downloaded '+image.split('@')[0])

CORE_BOOTSTRAPPING=False

def _of_step(step):
    """The core services that one step of the installation starts, in the order in which they start."""
    return [m.ID for m in sorted(plugins.load('services'),key=lambda m:getattr(m,'RESTART_ORDER',100)) if getattr(m,'STEP','')==step]

@backup_manager.operation_lock()
def start(slug,show_address=True):
    a=base.app(slug);e=read_env(base.ROOT/slug/'.env')
    service=next((m for m in plugins.load('services') if m.ID==slug),None)  # None: an application of the user
    waits=service.not_ready(e) if hasattr(service,'not_ready') else None
    if waits:base.abort(*waits)
    if shutil.disk_usage(base.ROOT).free<2*1024**3:raise SystemExit('Less than 2 GiB available: free space first.')
    pin_restored_images(slug)
    # Pull only active-profile images that are absent locally; never refresh a tag.
    ensure_images(slug)
    if hasattr(service,'before_start'):service.before_start()
    base.network();base.compose(slug,'up','-d','--wait','--wait-timeout',str(getattr(service,'START_SECONDS',180)),'--pull','never')
    if hasattr(service,'after_start'):service.after_start()
    _remember_intent(a,True)
    kuma.monitor(slug,True)
    if not CORE_BOOTSTRAPPING and slug not in _of_step('dns-core') and is_running('nginx-proxy-manager'):
        proxy.proxy_sync()
    # During an installation one summary of the addresses follows (I7).
    if show_address and a['url'] and not CORE_BOOTSTRAPPING and not base._MERGED and not os.environ.get('MLSK_PHASE'):web_address(a['url'].rstrip('/'))

def _remember_intent(entry,running):
    """`mlsk watch` reports a user application that is down only when it was meant to be up."""
    import app_intent,app_registry
    if app_registry.is_user_app(entry):app_intent.set_running(base.ROOT,entry['slug'],running)

@backup_manager.operation_lock()
def stop(slug):
    base.compose(slug,'--profile','*','stop')
    boot.forget(base.ROOT,slug)
    _remember_intent(base.app(slug),False)
    kuma.monitor(slug,False)

def is_running(slug):
    return bool(base.compose(slug,'ps','-q','--status','running',capture_output=True,text=True).stdout.strip())

def bootstrap_dns():
    """Only DNS and NPM to allow DNS-01 issuance before exposing web apps."""
    global CORE_BOOTSTRAPPING
    base.require_root();base.network();CORE_BOOTSTRAPPING=True
    try:
        with base.service_list('Starting services'):
            for slug in _of_step('dns-core'):start(slug)
    finally:CORE_BOOTSTRAPPING=False

def validate():
    import app_registry
    checked=app_registry.with_project(base.apps(),base.ROOT)
    wrong=0
    for a in checked:
        result=subprocess.run(base.compose_command(a['slug'],'config','--quiet'),capture_output=True,text=True)
        if result.returncode:
            wrong+=1
            _status('','The settings of '+a['name']+' are not correct:\n'+redact.redact_secrets(result.stderr.strip()),'error',file=sys.stderr)
    if wrong:raise SystemExit(1)
    _status('',f'The settings of all {len(checked)} services are correct','success')

def bootstrap_core():
    global CORE_BOOTSTRAPPING
    base.require_root();base.network()
    client=proxy.Npm();client.authenticate()
    if not proxy.existing_wildcard(client):raise RuntimeError('Complete the certificate setup first.')
    CORE_BOOTSTRAPPING=True
    try:
        with base.service_list('Starting services'):
            for slug in _of_step('core'):start(slug)
    finally:CORE_BOOTSTRAPPING=False
    proxy.proxy_sync()

def core_summary():
    """The addresses of the running core services, shown once after they are started (I7)."""
    rows=[(a['name'],a['url']) for a in base.apps() if a['url'] and a['slug'] in catalogue.core_slugs()
          and a['slug'] not in _of_step('dns-core') and is_running(a['slug'])]
    base.blank_line();_status('','The core services are running','success');print()
    for name,url in rows:print(f'    {name:<22} {url}')

def update_items():
    """The updates that What's Up Docker has found, as plain rows. Raises WudError with one sentence."""
    values=read_env(base.ROOT/'wud/.env')
    address=notifications.container_address('mlsk-wud',wud_api.PORT)
    if not address:raise wud_api.WudError("What's Up Docker is not running. Start it with: mlsk start wud")
    return wud_api.rows(wud_api.fetch(address,values.get('WUD_AUTH_ADMIN_USER',''),values.get('WUD_AUTH_ADMIN_PASSWORD','')))

def updates():
    """The updates that What's Up Docker has found, with the kind of each (45.2)."""
    try:items=update_items()
    except wud_api.WudError as error:
        _status('',str(error),'error');sys.exit(1)
    for line in wud_api.table(items):print(line)
    if any(item['kind']=='major' for item in items):
        print('  A major update may need migration. Read its release notes first.')
    if items:print('  Start an update with the button RUN at https://wud.'+catalogue.DOMAIN)

def homepage_repair(quiet=False):
    """Add the missing entries to the Homepage page. A problem never stops a start; the reason is shown and saved (41.1)."""
    status,reason,added=homepage_sync.sync(base.ROOT,devices.homepage_entries(base.ROOT,base.DOMAIN))
    if status=='refused':
        _status('','Homepage was left as it is: '+reason+'.','warning');print('  Details: '+str(base.ROOT/homepage_sync.DIAGNOSTICS));print('  Retry with: mlsk repair homepage')
    elif not quiet or added and not base.IN_LIST:
        _status('','Homepage: '+(str(len(added))+(' entry' if len(added)==1 else ' entries')+' added' if added else 'no entry is missing'),'success')
    return status

def beszel_setup():
    """Connect the Beszel hub and the agent of this server without a manual step (B2): the account comes from the
    hub's environment, the system is added through its API, and the agent starts when it has the key of the hub."""
    with base.one_line('Starting Beszel','Beszel' if base.IN_LIST else 'Beszel is running and sees this server'):
        state,refused=_beszel_connect()
    if state!='up':
        _status('','The Beszel hub does not see the agent yet (status: '+(state or 'unknown')+').','warning')
        print('  Look at: mlsk logs beszel   Retry with: mlsk internal beszel-setup')
    if refused:
        _status('','Beszel does not check the router and the internet yet: '+refused,'warning')
        print('  Retry with: mlsk internal beszel-setup')

def _beszel_connect():
    """Start the hub, set up the account and the system, start the agent. Returns the state the hub shows for this server and why
    the checks of the router and the internet could not be added (or None)."""
    if not is_running('beszel'):start('beszel')
    values=read_env(base.ROOT/'beszel/.env')
    address=notifications.container_address('mlsk-beszel',beszel_api.PORT)
    if not address:base.abort('The Beszel hub is not reachable on the melSanKel network:','mlsk logs beszel')
    network=load_setup()['network']
    try:
        found=beszel_api.prepare(address,values['USER_EMAIL'],values['USER_PASSWORD'],beszel_api.system_name(network,socket.gethostname()))
        wanted={'KEY':found['key'],'COMPOSE_PROFILES':'agent'}
        if any(values.get(k)!=v for k,v in wanted.items()):base.env_update('beszel',wanted)
        ensure_images('beszel')
        base.compose('beszel','up','-d','--wait','--wait-timeout','180','--pull','never')
        state=beszel_api.wait_up(address,found['token'],found['system']['id'])
        try:beszel_api.ensure_monitors(address,found['token'],found['system']['id'],{'Router':network['gateway'],'Internet':beszel_api.INTERNET})
        except beszel_api.BeszelError as error:return state,str(error)
        return state,None
    except beszel_api.BeszelError as error:
        raise RuntimeError(str(error)) from None

def list_services(everything=False):
    """Every service with its state and address (35.3). `everything`: also the containers behind them."""
    import app_registry,final_summary
    apps=[app for app in base.apps() if app['always'] or app_registry.is_user_app(app)]
    # Applications added with the App Manager follow the core services; one that is not deployed shows its stage.
    running=[app for app in apps if app['always'] or app['deployment']=='deployed']
    live=set(base.run(['docker','ps','--format','{{.Names}}'],capture_output=True,text=True).stdout.split())
    states=final_summary.service_states(base.ROOT,running,live)
    places={module.ID:module.place(base.HOST) for module in plugins.load('services') if hasattr(module,'place')}
    rows=[(states.get(app['slug']) or app['deployment'].upper(),app['name'],(app['url'] or places.get(app['slug']) or '-').rstrip('/')) for app in apps]
    _table(rows,head=('STATE','SERVICE','ADDRESS'))
    if everything:_containers({app['slug']:app['name'] for app in apps})

def _containers(names):
    """The containers as Docker sees them, and below them the addresses that are open on this server, one per line.
    `names`: {slug: name} of the services, for the owner of an address."""
    result=base.run(['docker','ps','-a','--format','{{.Names}}\t{{.Status}}\t{{.Ports}}'],capture_output=True,text=True)
    rows,open_=[],{}
    for name,state,ports in sorted(line.split('\t',2) for line in result.stdout.splitlines()):
        inner=set()
        for port in filter(None,ports.split(', ')):
            outside,_,inside=port.rpartition('->')
            first,_,last=inside.split('/')[0].partition('-')  # `80/tcp`, or a range such as `8000-8002/tcp`
            inner.add((int(first),inside.split('/')[0]))
            if outside:open_[outside]=name
        rows.append((name,state,', '.join(text for _,text in sorted(inner)) or '-'))
    _heading('CONTAINERS')
    name_width,status_width=(max([len(title),*(len(row[index]) for row in rows)]) for index,title in enumerate(('CONTAINER','STATUS')))
    print(f'  {"CONTAINER":<{name_width}}  {"STATUS":<{status_width}}  INNER PORTS')
    for name,state,inner in rows:
        print(f'  {name:<{name_width}}  {color_container_status(state)}{" "*(status_width-len(state))}  {inner}')
    _heading('OPEN PORTS')
    def owner(container):
        slug=container.removeprefix('mlsk-')
        return next((names[known] for known in sorted(names,key=len,reverse=True) if slug==known or slug.startswith(known+'-')),container)
    def order(address):
        host,_,port=address.rpartition(':')
        return host in ('127.0.0.1','[::1]'),host,int(port.split('-')[0]) if port.split('-')[0].isdigit() else 0
    lines=[(address,owner(open_[address])+(', only from this server' if order(address)[0] else '')) for address in sorted(open_,key=order)]
    if lines:columns(lines)
    else:print('  none')

def prepare_stage(stage,stacks,**kw):
    """Publish a staged application as a prepared project: with the update layer when WUD is on, owned by the melSanKel user."""
    import app_install,app_manifest
    manifest=app_manifest.validate_manifest(json.loads((Path(stage)/'manifest.json').read_text(encoding='utf-8')))
    return app_install.prepare_registered(Path(stage),Path(stacks),with_wud=manifest['integrations']['wud'],
                                          owner=(catalogue.USER_UID,catalogue.USER_GID),**kw)

class LabHost:
    """The machine as the App Manager engine sees it: Docker, proxy, DNS, Homepage and monitors."""
    def _project(self,slug):
        return ['--filter','label=com.docker.compose.project='+proxy.app_registry_project(slug)]
    def containers(self,slug):
        return base.run(['docker','ps','-aq',*self._project(slug)],capture_output=True,text=True).stdout.split()
    def container_names(self,slug):
        return base.run(['docker','ps','-a',*self._project(slug),'--format','{{.Names}}'],capture_output=True,text=True).stdout.split()
    def start(self,slug):
        start.__wrapped__(slug,show_address=False)  # the caller already holds the maintenance lock, and shows the address at the end
    def is_running(self,slug):
        return is_running(slug)
    def last_lines(self,slug):
        """What its containers said since their last start. Docker starts them again and again, so the end of the earlier try would stand above
        the reason. A try that has not said anything yet: the one before it."""
        import bot_device
        def said(name,*since):
            return base.run(['docker','logs','--timestamps',*since,'--tail','10',name],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).stdout
        found=[]
        for name in self.container_names(slug):
            started=base.run(['docker','inspect','--format','{{.State.StartedAt}}',name],capture_output=True,text=True).stdout.strip()
            found+=[name+'  | '+line for line in (said(name,'--since',started) or said(name)).splitlines()]
        lines=redact.redact_secrets(bot_device.recent_lines('\n'.join(found),time.strftime('%Y-%m-%d'),10)).splitlines()
        return [line[:300] for line in lines]
    def down(self,slug,volumes=False):
        args=['down','--remove-orphans']+(['--volumes'] if volumes else [])
        base.compose(slug,'--profile','*',*args)
        import app_intent
        app_intent.set_running(base.ROOT,slug,False);boot.forget(base.ROOT,slug)
    def dns_resolves(self,hostname):
        import selftest
        try:return base.HOST in selftest.dns_query(base.HOST,hostname)
        except OSError:return False
    def _npm(self):
        client=proxy.Npm();client.authenticate()
        return client
    def proxy_host(self,hostname):
        if not is_running('nginx-proxy-manager'):raise RuntimeError('Nginx Proxy Manager is not running.')
        for found in self._npm().request('/nginx/proxy-hosts'):
            if hostname in found.get('domain_names',[]):return found
        return None
    def proxy_sync(self):
        proxy.proxy_sync()
    def delete_proxy_host(self,ident):
        self._npm().request('/nginx/proxy-hosts/'+str(int(ident)),method='DELETE')
    def homepage_has(self,slug):
        state=base.ROOT/'homepage/config'/homepage_sync.STATE_NAME
        try:return slug in json.loads(state.read_text()).get('entries',{})
        except (OSError,ValueError):return False
    def homepage_sync(self):
        return homepage_sync.sync(base.ROOT,devices.homepage_entries(base.ROOT,base.DOMAIN))
    def homepage_remove(self,slug):
        homepage_sync.remove(base.ROOT,slug)
    def monitor(self,slug,active):
        kuma.monitor(slug,active)
    def delete_monitor(self,slug):
        return kuma.delete_monitor(slug)

def restart(slug):
    """Restart one service and wait until it is healthy; settings that were changed are applied too."""
    app=base.app(slug)
    if not is_running(slug):base.abort(app['name']+' is not running. Start it with:','mlsk start '+slug)
    with base.one_line('Restarting '+app['name'],app['name']+' was restarted'):
        base.compose(slug,'--profile','*','restart',capture_output=True,text=True)
        base.compose(slug,'up','-d','--wait','--wait-timeout','180','--pull','never')

def show_logs(slug):
    """The recent log of a service, followed until Ctrl+C (also the agent of Beszel)."""
    entry=base.app(slug)
    listed=base.compose(slug,'--profile','*','ps','-a','--format','json',capture_output=True,text=True).stdout
    wait=sys.stdout.isatty()
    service_log.follow(entry['name'],base.compose_command(slug,'--profile','*',*(service_log.ARGUMENTS if wait else service_log.PAST)),service_log.containers(listed),wait)

def image_mode():
    """verified or latest: chosen once at the installation (config.toml)."""
    try:return load_setup().get('images',{}).get('mode','verified')
    except (OSError,ValueError,RuntimeError):return 'verified'

DNS_TRIES=10  # Pi-hole reads its lists again after a start: one try every second

def repair_dns():
    """Start Pi-hole when it does not run, apply its saved settings, and ask it for an address of this server."""
    import selftest
    name='vault.'+base.DOMAIN
    found=None
    try:
        with base.one_line('Checking Pi-hole','Pi-hole is running, your addresses lead to this server'):
            base.compose('pihole','up','-d','--wait','--wait-timeout','180','--pull','never')
            for number in range(DNS_TRIES):
                if number:time.sleep(1)
                try:found=selftest.dns_query(base.HOST,name)
                except OSError:found=None
                if found and base.HOST in found:return
            raise LookupError
    except LookupError:pass  # said below, when the line of the progress is gone
    if found is None:base.abort('Pi-hole is running but does not answer. Look at its log:','mlsk logs pihole')
    base.abort(name+' leads to '+(', '.join(found) or 'nothing')+', not to this server ('+base.HOST+'). Look at:','mlsk doctor')

def repair_files():
    """After a WUD update: give the compose files the owner and mode of their .env (5c.12) and write the digest
    back into every image line that WUD rewrote with the tag alone, so that the image stays pinned."""
    base.require_root()
    import diagnose,app_registry
    # User applications keep their own Compose files: only the core is repaired.
    slugs=[app['slug'] for app in app_registry.core_apps(base.apps())]
    pinned=[];unknown=[]
    # Latest mode: no digest is ever written back; only the owner and the mode are repaired.
    for path,image in ([] if image_mode()=='latest' else diagnose.unpinned_images(base.ROOT,slugs)):
        digest=diagnose.local_digest(image)
        if digest and diagnose.pin_image(path,image,digest):pinned.append(str(path.relative_to(base.ROOT)).replace('/compose.yaml','')+' ('+image+')')
        else:unknown.append(image)
    problems=diagnose.ownership_problems(base.ROOT,slugs)
    for path,uid,gid,mode in problems:
        os.chown(path,uid,gid);path.chmod(mode)
    if pinned:_status('','Digest written back: '+', '.join(pinned),'success')
    if problems:_status('','Owner and mode fixed: '+', '.join(str(path.relative_to(base.ROOT)) for path,_,_,_ in problems),'success')
    if unknown:_status('','No digest is known for '+', '.join(unknown)+'. Pull the image (docker compose pull in its folder), then run this again.','warning')
    if not (pinned or problems or unknown):_status('','The files of the services are in order','success')

def _setup_clean(q):
    q.add_argument('--dry-run', action='store_true')

@registry.command('clean', docker=True, setup=_setup_clean, rows=[('BACKUP AND MAINTENANCE', 480, 'mlsk clean --dry-run', 'Preview unused Docker resources'), ('BACKUP AND MAINTENANCE', 490, 'mlsk clean', 'Clean cache and dangling images')])
def _run_clean(a):
    with backup_manager.operation_lock():cleanup.clean(dry_run=a.dry_run)
    return

def _setup_uninstall(q):
    q.add_argument('--dry-run', action='store_true')
    q.add_argument('--json', action='store_true', help=argparse.SUPPRESS)
    q.add_argument('--over-tailscale', action='store_true', help='Remove although this session runs through Tailscale and will end')

@registry.command('uninstall',also=('remove','delete'),setup=_setup_uninstall, rows=[('BACKUP AND MAINTENANCE', 600, 'mlsk uninstall --dry-run', 'Preview what will be removed'), ('BACKUP AND MAINTENANCE', 610, 'mlsk uninstall', 'Remove melSanKel and everything it installed. Type the host name to confirm; backups are never touched')])
def _run_uninstall(a):
    if os.geteuid()!=0:
        if not shutil.which('sudo'):
            raise SystemExit('Sudo is not installed. Contact an administrator.')
        peer=os.environ.get('SSH_CONNECTION','').split()
        args=['sudo','MLSK_SSH_PEER='+(peer[0] if peer else ''),
              sys.executable,str(base.PROGRAM),'uninstall']
        if a.dry_run:args.append('--dry-run')
        if a.json:args.append('--json')
        if a.over_tailscale:args.append('--over-tailscale')
        sys.exit(subprocess.call(args))
    sys.exit(uninstall_module.run_cli(dry_run=a.dry_run,json_output=a.json,over_tailscale=a.over_tailscale))

def _setup_list(q):
    q.add_argument('--all', action='store_true')

@registry.command('list',also=('services','ls','ps','addresses'),docker=True, setup=_setup_list, rows=[('GET STARTED', 50, 'mlsk list [--all]', 'List the services with their state and address (--all: also the containers, how long they run and their ports)')])
def _run_list(a):
    list_services(a.all)

def _setup_start(q):
    q.add_argument('slug')

def _setup_stop(q):
    q.add_argument('slug')

def _setup_restart(q):
    q.add_argument('slug')

@registry.command('start', docker=True, setup=_setup_start, rows=[('START AND STOP', 260, 'mlsk start SERVICE', 'Start one service')])
@registry.command('stop', docker=True, setup=_setup_stop, rows=[('START AND STOP', 270, 'mlsk stop SERVICE', 'Stop one service')])
@registry.command('restart', docker=True, setup=_setup_restart, rows=[('START AND STOP', 280, 'mlsk restart SERVICE', 'Restart one service and wait until it is healthy')])
def _run_start(a):
    import app_lifecycle_notifications,app_registry
    base.require_deployed(a.slug)
    action={'start':start,'stop':stop,'restart':restart}[a.cmd]
    before=is_running(a.slug)
    app_lifecycle_notifications.run_command(base.ROOT,a.slug,a.cmd,action,is_running)
    # A restart leaves everything as it was, and so does starting what runs already.
    if a.cmd!='restart' and before!=(a.cmd=='start'):history.add('service.started' if a.cmd=='start' else 'service.stopped',id=a.slug,name=app_registry.names(base.ROOT).get(a.slug,a.slug))

def _setup_logs(q):
    q.add_argument('slug')

@registry.command('logs',also=('log',),docker=True, setup=_setup_logs, rows=[('START AND STOP', 290, 'mlsk logs SERVICE', 'Follow its recent logs')])
def _run_logs(a):
    show_logs(a.slug)

@registry.command('core-summary')
def _run_core_summary(a):
    core_summary()

@registry.command('bootstrap-dns', internal=True)
def _run_bootstrap_dns(a):
    bootstrap_dns()

def _setup_repair(q):
    q.add_argument('service', choices=['proxy', 'dns', 'kuma', 'homepage', 'files'])

@registry.command('repair', docker=True, setup=_setup_repair, rows=[('BACKUP AND MAINTENANCE', 580, 'mlsk repair proxy|dns|kuma|homepage', 'Repair proxy hosts, local DNS, the Kuma link or the Homepage entries'), ('BACKUP AND MAINTENANCE', 590, 'sudo mlsk repair files', 'After an update: fix the owner of the compose files and write the image digests back')])
def _run_repair(a):
    if a.service=='proxy':proxy.proxy_sync(announce=True)
    elif a.service=='homepage':homepage_repair()
    elif a.service=='kuma':kuma.kuma_setup(repair=True)
    elif a.service=='files':repair_files()
    else:repair_dns()

@registry.command('updates',also=('update','upgrade'),docker=True, rows=[('ACCOUNTS AND SERVICES', 369, 'mlsk updates', "List the updates that What's Up Docker found, with their kind (major, minor, patch, digest)")])
def _run_updates(a):
    updates()

@registry.command('beszel-setup', internal=True)
def _run_beszel_setup(a):
    beszel_setup()

@registry.command('bootstrap-core', internal=True)
def _run_bootstrap_core(a):
    bootstrap_core()

@registry.command('validate', rows=[('ADVANCED', 950, 'mlsk validate', 'Check the settings files of all services')])
def _run_validate(a):
    validate()
