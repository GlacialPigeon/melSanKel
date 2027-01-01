"""mlsk app: your own applications. The commands a person uses; the building blocks are in cli/apps_tools.py."""
import contextlib, json, os
from pathlib import Path
from terminal_format import blank_line, columns, command_block, heading, status, table, web_address, output as print
import app_registry
import backup_manager
import devices
import history
from app_manifest import ManifestError
from interaction import ask
from setup_config import load as load_setup
import cli.registry as registry
import cli.base as base
import cli.services as services

ACTIONS = ('wizard', 'list', 'deploy', 'remove', 'recover', 'inspect', 'apply', 'adopt')
SECTION = 'YOUR OWN APPS'


def _setup_app(q):
    q.add_argument('action', choices=list(ACTIONS))
    q.add_argument('file', nargs='?')
    q.add_argument('--delete-data', action='store_true', help='remove: also delete the folder and volumes (asks to type the name)')
    q.add_argument('--json', action='store_true', help='list: print JSON instead of the table')


@registry.command('app',also=('apps','deploy'),docker=True, setup=_setup_app, help='Add, deploy and remove your own applications', runtime=False, rows=[
    (SECTION, 70, 'sudo mlsk app wizard', 'Add your own application step by step: a Docker image or a folder with a Compose file'),
    (SECTION, 75, 'sudo mlsk app apply DIR', 'Add every application of a folder, one after the other; each has its own folder with a compose.yaml'),
    (SECTION, 80, 'sudo mlsk app deploy APP', 'Start an application that you added: with its address, its monitor and its link on Homepage'),
    (SECTION, 90, 'sudo mlsk app remove APP [--delete-data]', 'Remove an application. Its folder and data stay, --delete-data deletes them too'),
    (SECTION, 100, 'sudo mlsk app recover APP', 'Undo a start that was interrupted'),
    (SECTION, 105, 'sudo mlsk app adopt FOLDER', 'Take back an application whose folder stayed after mlsk uninstall; then start it with deploy'),
    (SECTION, 110, 'mlsk app inspect FILE', 'Show what a Compose file or its folder holds and what the wizard will ask you about'),
    (SECTION, 170, 'mlsk app list [--json]', 'Your applications, their state and address')])
def _run_app(a):
    handler = {'wizard': _wizard, 'apply': _apply, 'list': _list, 'inspect': _inspect, 'adopt': _adopt}.get(a.action, _engine)
    try:handler(a)
    except ManifestError as error:  # its reason stands after a colon elsewhere, here it is the whole sentence
        text=str(error)
        base.abort(text[:1].upper()+text[1:])


def _names():
    return app_registry.names(base.ROOT)


def _state(slug):
    """saved, prepared or deployed; None for an application that nobody added."""
    found=[r['entry'].get('deployment','saved') for r in app_registry.read_user_apps(base.ROOT) if r['entry']['slug']==slug]
    return found[0] if found else None


def _start(slug):
    """Prepare its folder when only the answers are saved, then start it. The caller holds the lock."""
    import app_drafts, app_engine
    if _state(slug)=='saved':
        try:services.prepare_stage(app_drafts.draft_directory(base.ROOT,slug),base.ROOT)
        except ManifestError as error:raise app_engine.EngineError(_names().get(slug,slug)+' cannot be started: '+str(error)+'.') from error
    return app_engine.deploy(base.ROOT,slug,services.LabHost())


def _started(outcome):
    """After the lines of the start: where it is, and what the person should know."""
    if outcome['address']:
        blank_line();print('  Open it in the browser:');web_address(outcome['address'].rstrip('/'))
        # Its web service is in the same network as Mailpit, so the short name is enough.
        print('  If it can send mail, enter this in its settings:')
        columns([('Server','mailpit'),('Port','1025, without encryption and password')],indent='    ')
    _notes(outcome['warnings'])


def _notes(texts):
    for text in texts:status('',text,'warning')


def _add_device(device):
    """Its address, monitor and link, or nothing of them."""
    host,name,address=services.LabHost(),device['name'],devices.hostname(device,base.DOMAIN)
    warnings=[]
    try:
        with backup_manager.operation_lock(),base.one_line('Adding '+name,name+' opens at '+devices.url(device,base.DOMAIN)):
            if host.proxy_host(address):
                raise ValueError(f'The address {address} is already used in Nginx Proxy Manager. Remove it there first, or choose another one.')
            devices.save(base.ROOT,device)
            try:
                host.proxy_sync()
                if not (host.proxy_host(address) or {}).get('certificate_id'):raise RuntimeError(f'{address} could not be added in Nginx Proxy Manager.')
                monitors=base.ROOT/'autokuma/monitors'
                if device['kuma'] and monitors.is_dir():
                    with (monitors/(device['slug']+'.json')).open('x',encoding='utf-8') as stream:
                        app_registry.give_to_owner(stream.fileno(),monitors)
                        stream.write(devices.monitor(device,base.DOMAIN))
                    (monitors/(device['slug']+'.json')).chmod(0o640)
                if device['homepage']:
                    state,reason,_=host.homepage_sync()
                    if state=='refused':warnings.append('Homepage has no link to it, its page was left as it is: '+reason)
            except BaseException:
                _drop_device(device,host);raise
    except (OSError,ValueError,RuntimeError) as error:
        base.abort(f'{name} was not added. '+str(error),*getattr(error,'commands',()))
    history.add('device.added',id=device['slug'],name=name)
    if device['host']!=load_setup()['network']['gateway']:  # the router keeps its own address
        print(f"  Its address must stay the same: reserve {device['host']} in your router.")
    _notes(warnings)

def _drop_device(device,host):
    """Take everything away again that was made for it. Returns what is still there."""
    left=[]
    def attempt(what,action):
        try:
            if action() is False:left.append(what)
        except (OSError,ValueError,RuntimeError):left.append(what)
    def address():
        found=host.proxy_host(devices.hostname(device,base.DOMAIN))
        # One that the person pointed somewhere else is theirs.
        if found and found.get('forward_host')==device['host']:host.delete_proxy_host(found['id'])
    attempt('its address in Nginx Proxy Manager',address)
    attempt('its monitor in Uptime Kuma',lambda:host.delete_monitor(device['slug']))
    attempt('its link on Homepage',lambda:host.homepage_remove(device['slug']))
    devices.forget(base.ROOT,device['slug'])
    return left

def _device_action(a,device):
    name=device['name']
    if a.action!='remove':base.abort(name+' is a device in your network, there is nothing to start. Look at it with:','mlsk app list')
    with backup_manager.operation_lock(),base.one_line('Removing '+name,name+' was removed. The device itself stays as it is'):
        left=_drop_device(device,services.LabHost())
    history.add('device.removed',id=device['slug'],name=name)
    if left:_notes(['This is still there, delete it yourself: '+', '.join(left)])

def _wizard(a):
    import app_wizard, app_drafts, app_engine
    if os.geteuid()!=0:  # the answers are saved in protected files: say so before the questions, not after them
        base.abort('The wizard saves the application in protected files, so it needs sudo:','sudo mlsk app wizard')
    base.apply_runtime()
    known,own=base.apps(),devices.read(base.ROOT)
    request=app_wizard.collect(base.DOMAIN,server=base.HOST,taken={entry['slug'] for entry in [*known,*own]},
                               hosts={app.get('hostname') for app in known}|{devices.hostname(device,base.DOMAIN) for device in own},
                               groups=[*(app.get('group') for app in known if not app.get('always')),*(device['homepage']['group'] for device in own if device['homepage'])])
    if request.get('cancelled'):
        blank_line();print('  Nothing was added.')
        return
    blank_line()
    if request['mode']=='device':return _add_device({key:value for key,value in request.items() if key!='mode'})
    with backup_manager.operation_lock():
        if request['mode']=='image':
            app_drafts.create_image(
                base.ROOT,request['image'],request['name'],request['slug'],
                base.DOMAIN,port=request['port'],subdomain=request['subdomain'],
                data_path=request.get('data_path'),env=request.get('env') or None,
                integrations=request.get('integrations'),backup_exclude=request.get('backup_exclude'),homepage=request.get('homepage'))
        else:
            app_drafts.create_compose(
                base.ROOT,Path(request['source']),request['name'],request['slug'],
                base.DOMAIN,service=request['service'],port=request['port'],
                subdomain=request['subdomain'],
                include_folder=request.get('include_folder',False),
                accept_review=request.get('accept_review',False),
                integrations=request.get('integrations'),backup_exclude=request.get('backup_exclude'),homepage=request.get('homepage'))
    status('',request['name']+' was added','success')
    if not request.get('start'):
        blank_line();print('  Start it with:');blank_line()
        command_block('sudo mlsk app deploy '+request['slug'])
        return
    try:
        with backup_manager.operation_lock():outcome=_start(request['slug'])
    except app_engine.EngineError as error:
        text='\n'.join([*error.reason(),*([] if error.commands else [*([''] if error.log else []),'When it is fixed, start it with:'])])
        base.abort(text,*(error.commands or ('sudo mlsk app deploy '+request['slug'],)))
    _started(outcome)


def _apply(a):
    import app_drafts, app_engine, app_import, apps_folder
    if not a.file:base.abort('Say which folder holds your applications, for example:','sudo mlsk app apply ~/apps')
    base.apply_runtime();base.require_root()
    host=services.LabHost()
    def create(item,accepted):
        return app_drafts.create_compose(base.ROOT,item.compose,item.name,item.slug,base.DOMAIN,service=item.service,
            port=item.port,subdomain=item.subdomain,include_folder=True,accept_review=accepted,integrations=item.integrations,backup_exclude=item.backup_exclude,homepage=item.homepage)
    def prepare(item):
        draft=app_drafts.draft_directory(base.ROOT,item.slug)
        services.prepare_stage(draft,base.ROOT)
    def deploy(item):
        return app_engine.deploy(base.ROOT,item.slug,host)['address']
    with backup_manager.operation_lock():
        results=apps_folder.apply(a.file,state_of=_state,preflight=app_import.deployment_preflight,
                                  create=create,prepare=prepare,deploy=deploy)
    apps_folder.show(results)
    if apps_folder.exit_code(results):raise SystemExit(2)


def _adopt(a):
    import app_adopt
    if not a.file:base.abort('Say which folder in '+str(base.ROOT)+' it is, for example:','sudo mlsk app adopt whoami')
    base.apply_runtime();base.require_root()
    with backup_manager.operation_lock():result=app_adopt.adopt(base.ROOT,a.file,base.DOMAIN)
    status('',_names().get(result['slug'],result['slug'])+' is one of your applications again','success')
    _notes(result['notices'])
    blank_line();print('  Start it with:');blank_line()
    command_block('sudo mlsk app deploy '+result['slug'])


UNDONE = {'started': 'its containers', 'npm': 'its address', 'homepage': 'its link on Homepage', 'monitor': 'its monitor in Uptime Kuma'}


def _engine(a):
    """deploy, remove and recover: the engine does the work, this only asks and reports."""
    import app_engine as engine
    if not a.file:base.abort('Say which application, for example:',('sudo ' if a.action!='list' else '')+'mlsk app '+a.action+' whoami')
    base.apply_runtime();base.require_root()
    device=devices.find(base.ROOT,a.file)
    if device:return _device_action(a,device)
    again='sudo mlsk app deploy '+a.file
    try:
        with backup_manager.operation_lock():
            if a.action=='deploy':
                _started(_start(a.file))
                return
            name=engine._record(base.ROOT,a.file)['entry']['name']
            if a.action=='recover':
                undone=[UNDONE[key] for key in engine.recover(base.ROOT,a.file,services.LabHost()) if key in UNDONE]
                status('','The interrupted start of '+name+' is undone'+(': '+', '.join(undone) if undone else ''),'success')
                blank_line();print('  Start it again with:');blank_line();command_block(again)
                return
            typed=lambda:ask('type '+name+' to delete its folder and all its data (Enter cancels)',optional=True)
            with base.one_line('Removing '+name,name+(' and all its data are deleted' if a.delete_data else ' was removed, its folder and data are still there')) \
                    if not a.delete_data else contextlib.nullcontext():
                result=engine.remove(base.ROOT,a.file,services.LabHost(),delete_data=a.delete_data,confirm=typed)
            if a.delete_data:status('',name+' and all its data are deleted','success')
            _notes(result['warnings'])
            if not a.delete_data:
                blank_line();print('  Start it again with:');blank_line();command_block(again)
    except engine.EngineError as error:
        base.abort('\n'.join(error.reason()),*error.commands)


def _list(a):
    base.apply_runtime()
    records=app_registry.read_user_apps(base.ROOT)
    if not a.json:
        import final_summary
        entries,own=[record['entry'] for record in records],devices.read(base.ROOT)
        if own:
            heading('DEVICES IN YOUR NETWORK')
            table([(device['name'],devices.url(device,base.DOMAIN),devices.where(device)) for device in own])
            if not entries:return
        if not entries:
            print('  No applications yet. Add one with:');blank_line();command_block('sudo mlsk app wizard');return
        started=[entry for entry in entries if entry.get('deployment','saved')=='deployed']
        states=final_summary.service_states(base.ROOT,started) if started else {}
        heading('YOUR APPLICATIONS')
        table([(states.get(entry['slug'],'NOT STARTED'),entry['name'],
                'https://'+entry['hostname'] if entry in started and entry.get('hostname') else '') for entry in entries])
        waiting=[entry for entry in entries if entry not in started]
        if waiting:
            blank_line();print('  '+', '.join(entry['name'] for entry in waiting)+(' was' if len(waiting)==1 else ' were')+' added, but not started. Start with:');blank_line()
            command_block(*('sudo mlsk app deploy '+entry['slug'] for entry in waiting))
        return
    print(json.dumps([{'slug': record['entry']['slug'],
                       'name': record['entry']['name'],
                       'deployment': record['entry'].get('deployment', 'saved')}
                      for record in records], indent=2, ensure_ascii=False))


def _added(source):
    """The entry of the application whose own folder this file is in, or None. Also without an installation: then nothing is added."""
    try:
        base.apply_runtime()
        folder=source.resolve().parent
        return next((r['entry'] for r in app_registry.read_user_apps(base.ROOT) if folder==base.ROOT/r['entry']['slug']),None)
    except (OSError,ValueError,RuntimeError,ManifestError):return None

def _with_updates(document,folder):
    """The images that really run: What's Up Docker writes a new version into the managed layer and leaves the file of the person alone."""
    import yaml
    try:layer=(yaml.safe_load((folder/'compose.melsankel.yaml').read_text()) or {}).get('services') or {}
    except (OSError,ValueError,yaml.YAMLError):layer={}
    services={}
    for name,service in document['services'].items():
        plain=lambda image:str(image or '').split('@')[0]
        first,now=plain(service.get('image')),plain((layer.get(name) or {}).get('image'))
        if first and now and first!=now:
            same=first.rpartition(':')[0]==now.rpartition(':')[0]
            service={**service,'image':f"{now}, added as {first.rpartition(':')[2] if same else first}"}
        services[name]=service
    return {**document,'services':services}

def _say_added(entry):
    import final_summary
    name=entry['name']
    if entry.get('deployment','saved')!='deployed':
        print(f'  {name} is added already, but not started. Start it with:');blank_line();command_block('sudo mlsk app deploy '+entry['slug']);return
    state=final_summary.service_states(base.ROOT,[entry])[entry['slug']]
    if state=='RUNNING':print(f'  {name} is added already and runs.')
    elif state=='STOPPED':print(f'  {name} is added already, but it does not run. Start it with:');blank_line();command_block('mlsk start '+entry['slug'])
    else:print(f'  {name} is added already. How it is now:');blank_line();command_block('mlsk app list')

def _inspect(a):
    import app_import, app_review, app_wizard
    if not a.file:base.abort('Say which Compose file or folder, for example:','mlsk app inspect ~/apps/whoami')
    given=Path(a.file).expanduser()
    if not given.exists():base.abort('There is no '+('folder ' if a.file.endswith('/') else 'file ')+str(given))
    source=app_wizard.compose_file_in(str(given))
    if source is None:base.abort('There is no compose.yaml in '+str(given))
    checked=app_import.deployment_preflight(source)
    heading('COMPOSE FILE')
    document=app_import.inspect_compose(source)
    entry=_added(source)
    if entry:
        app_review.show_file(_with_updates(document,source.parent),checked['findings'],[])
        blank_line();_say_added(entry)
        return
    app_review.show_file(document,checked['findings'],checked['blockers'])
    if checked['blockers']:return
    blank_line();print(('  Add it with:' if checked['findings'] else '  Nothing here needs a review. Add it with:'));blank_line()
    command_block('sudo mlsk app wizard')
