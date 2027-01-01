"""mlsk extra: the optional services, one at a time. mlsk scanner: the shared folder for scanners, which belongs to Paperless."""
import contextlib, shutil, subprocess, sys
from pathlib import Path
from terminal_format import blank_line, columns, command_block, heading as _heading, status as _status
from terminal_format import output as print
import backup_changes
import backup_manager
import backup_service
import catalogue
import extras
import host_checks
import history
import history_versions
import interaction
import mail_relay
import setup_config
import vault_sync
from catalogue import read_env
import cli.registry as registry
import cli.access as access
import cli.base as base
import cli.services as services

SCANNER='scanner'

def _menu(*labels):
    blank_line()
    for number,label in enumerate(labels,1):print(f'  [{number}] {label}')
    blank_line()
    answer=int(interaction.choice(tuple(str(n) for n in range(1,len(labels)+1))))
    blank_line()
    return answer

def _module(name,offered):
    found=next((module for module in offered if name and name.lower() in (module.ID,module.LABEL.lower())),None)
    if not found:base.abort((f"There is no extra '{name}'." if name else 'Which one?')+' The extras are: '+', '.join(module.ID for module in offered))
    return found

def _save(config):
    setup_config.save(setup_config.config_path(),config,replace=True)
    catalogue.configure(config)

def _generate():
    result=subprocess.run(['bash',*access._script('generate.sh'),'write'],capture_output=True,text=True)
    if result.returncode:raise RuntimeError('The settings of the service could not be prepared: '+((result.stderr or result.stdout).strip().splitlines() or ['no reason was given'])[-1][:200])

def _set_up(config,module,answers):
    """Its settings, then its start. When that does not work, the choice is taken back, and what it has already stays for the next try."""
    before={**config,'extras':extras.saved(config)}
    from_nothing=not (base.ROOT/module.ID/'.env').exists()
    _save({**config,'extras':extras.with_added(config,module.ID,answers)})
    try:
        with base.no_line(f'Preparing {module.LABEL}'):_generate()
        if from_nothing:vault_sync.new_password(base.ROOT,module.ID).touch(mode=0o600)
        sender=mail_relay.saved(base.ROOT).get('sender')
        if sender and hasattr(module,'MAIL_SENDER'):base.env_update(module.ID,{module.MAIL_SENDER:sender})
        services.start(module.ID,show_address=False)
    except BaseException:
        _save(before)
        subprocess.run(['bash',*access._script('generate.sh'),'write'],capture_output=True)
        raise
    services.homepage_repair(quiet=True)

def show():
    config=setup_config.load()
    _heading('EXTRAS')
    chosen=extras.chosen(config)
    columns([(module.LABEL,'on' if module.ID in chosen else 'not installed') for module in extras.offered()])
    blank_line()
    missing=[module.ID for module in extras.offered() if module.ID not in chosen]
    if missing:
        print('  Add one:');blank_line();command_block(*(f'sudo mlsk extra add {name}' for name in missing))
    else:
        print('  Remove one:');blank_line();command_block(*(f'sudo mlsk extra remove {name}' for name in chosen if name!=SCANNER))

def add(name):
    config=setup_config.load();module=_module(name,extras.offered())
    if module.ID in extras.chosen(config):
        _status('',f'{module.LABEL} is installed already','success');return
    _heading(module.LABEL.upper())
    for line in module.EXTRA.splitlines():print('  '+line)
    blank_line()
    note=extras.memory_note([*extras.chosen(config),module.ID],host_checks.memory_total(),host_checks.dynamic_memory())
    if note:_status('',note,'warning');blank_line()
    space=getattr(module,'SPACE_GIB',0)
    if min(shutil.disk_usage(place).free for place in ('/',base.ROOT))<space*1024**3:base.abort(f'{module.LABEL} needs {space} GiB of free disk space, and there is less.')
    # What was kept at an earlier removal goes on with the answers of that time.
    kept=(base.ROOT/module.ID/'.env').is_file() and (not hasattr(module,'OPTION') or module.OPTION['key'] in extras.saved(config))
    answers={} if kept else extras.ask_option(module)
    if answers:blank_line()
    _set_up(config,module,answers)
    entry=base.app(module.ID)
    history_versions.look_quietly(base.ROOT,tell=False,only=module.ID)
    history.add('service.installed',id=module.ID,name=module.LABEL)
    _status('',f'{module.LABEL} is installed: '+entry['url'].rstrip('/'),'success')
    base.save_in_vaultwarden()
    if hasattr(module,'installed_note'):
        blank_line();print('  '+module.INSTALLED_TITLE);blank_line();columns(module.installed_note(base.ROOT),indent='    ')
    for text in getattr(module,'INSTALLED_TEXT',()):blank_line();print('  '+text)
    if hasattr(module,'INSTALLED_NEXT'):
        blank_line();print('  '+module.INSTALLED_NEXT[0]);blank_line();command_block(module.INSTALLED_NEXT[1])

def _forget_copies(module):
    """Everything about one service in the backups. Returns the places that could not be reached."""
    left=[]
    for name in backup_manager.selected():
        try:
            place=backup_changes.store(name)
            if place.exists():place.forget(module.ID)
        except (OSError,RuntimeError,ValueError):left.append(backup_changes.rules.LABELS[name])
    if backup_manager.selected():
        with contextlib.suppress(backup_manager.LocalUnavailable):  # it is in `left` already
            for path in backup_service.copies(module.ID,backup_manager.staging_directory()):
                path.unlink();Path(str(path)+'.sha256').unlink(missing_ok=True)
    return left

def _take_away(config,module,delete):
    """The containers, the address, the monitor and the link; with `delete` the folder too. Returns notes for the person."""
    host,notes=services.LabHost(),[]
    entry=base.app(module.ID)
    base.compose(module.ID,'down',*(['--volumes'] if delete else []))
    for what,action in (('its monitor in Uptime Kuma',lambda:host.delete_monitor(module.ID)),
                        ('its address in Nginx Proxy Manager',lambda:_drop_address(host,entry)),
                        ('its link on Homepage',lambda:host.homepage_remove(module.ID))):
        try:done=action()
        except (OSError,RuntimeError,SystemExit,ValueError):done=False
        if done is False:notes.append('This is still there, delete it yourself: '+what)
    _save({**config,'extras':extras.without(config,module.ID)})
    _generate()
    if delete:
        if hasattr(module,'delete_data'):module.delete_data(base.ROOT)
        if base.ROOT/module.ID==base.ROOT or (base.ROOT/module.ID).is_symlink():raise RuntimeError('Unexpected folder: '+str(base.ROOT/module.ID))
        shutil.rmtree(base.ROOT/module.ID)
    return notes

def _drop_address(host,entry):
    found=host.proxy_host(entry['hostname']) if entry['url'] else None
    if found:host.delete_proxy_host(found['id'])

def remove(name):
    config=setup_config.load();module=_module(name,extras.offered())
    if module.ID not in extras.chosen(config):
        folder=base.ROOT/module.ID
        base.abort(f'{module.LABEL} is not installed'+(f'. What it had is in {folder}' if folder.is_dir() else ''))
    _heading('REMOVE '+module.LABEL.upper())
    keeps=getattr(module,'KEEPS','data')
    print(f'  What happens to the {keeps}?')
    answer=_menu('Keep them on this server','Delete them, also the backups of them' if getattr(module,'CHANGES_ONLY',False) else 'Delete them','Cancel')
    if answer==3:
        print('  Nothing was changed.');return
    if answer==2:
        print(f'  This cannot be undone: the {keeps} in {module.LABEL} are deleted, all of them.')
        word=interaction.ask(f'type {module.LABEL} to continue (Enter cancels)',optional=True)
        blank_line()
        if (word or '').strip().lower()!=module.LABEL.lower():
            print('  Nothing was changed.');return
    left=[];where=module.kept_in(base.ROOT) if hasattr(module,'kept_in') else base.ROOT/module.ID
    keeps_text=f'The {keeps} are'
    with backup_manager.operation_lock():
        for other in [part for part in extras.modules() if getattr(part,'EXTRA_OF','')==module.ID and part.ID in extras.chosen(config)]:
            _take_away(config,other,True);config=setup_config.load()
        notes=_take_away(config,module,answer==2)
        history.add('service.removed',id=module.ID,name=module.LABEL,holds=keeps,deleted=answer==2)
        if answer==2 and getattr(module,'CHANGES_ONLY',False):left=_forget_copies(module)
    _status('',f'{module.LABEL} is removed'+('' if answer==1 else f', the {keeps} too'),'success')
    if answer==1:
        print(f'  {keeps_text} in {where}.'+(' New backups do not hold them any more.' if getattr(module,'CHANGES_ONLY',False) else ''))
        print('  To use them again:');blank_line();command_block(f'sudo mlsk extra add {module.ID}')
    if left:_status('',f"The backups of its {keeps} could not be deleted on: {', '.join(left)}",'warning')
    for note in notes:_status('',note,'warning')
    # Which names lead to this server from outside is known only there, so this is a hint.
    if hasattr(module,'FROM_OUTSIDE') and any(hasattr(way,'publishable') for way in catalogue.ACCESS):
        print('  If it was open from outside, choose the services again:');blank_line();command_block('mlsk access')

# --- scanners ---------------------------------------------------------------------------------------------------------------------

def _scanner():return next(module for module in extras.modules() if module.ID==SCANNER)

def _port_taken(port):
    """Something else on this server shares folders already."""
    result=subprocess.run(['ss','-Hltn',f'sport = :{port}'],capture_output=True,text=True)
    return bool(result.stdout.strip())

def scanner_show():
    module=_scanner();env=read_env(base.ROOT/SCANNER/'.env')
    share=module.place(base.HOST)
    columns([('Folder',share),('On server',str(base.ROOT/module.EXTRA_OF/'consume')),('Username',env[module.CREDENTIALS[0]]),('Password','in Vaultwarden, entry "'+module.LABEL+'"')])
    names=module.group_folders(base.ROOT)
    if names:
        blank_line();print('  Every group has a folder of its own. Its documents get the name of the group as a tag:');blank_line()
        for name in names:print(f'    {share}\\{name}')
    blank_line()
    print('  What a scanner saves there goes to Paperless and disappears from the folder. It works only in your network.')

def scanner_on():
    config=setup_config.load();module=_scanner()
    if module.EXTRA_OF not in extras.chosen(config):base.abort('Scans go to Paperless, and it is not installed. Add it first:',f'sudo mlsk extra add {module.EXTRA_OF}')
    if SCANNER not in extras.chosen(config):
        if _port_taken(module.PORT):base.abort('This server shares folders with another program already (Samba), so the folder for scanners cannot be added.')
        _set_up(config,module,{})
        history_versions.look_quietly(base.ROOT,tell=False,only=SCANNER)
        before=any(item.get('event') in ('scanner.on','scanner.off') for item in history.load(base.ROOT,history.CHANGES))
        history.add('scanner.on')
        _status('','Scanners can save to this server','success')
        base.save_in_vaultwarden()
        blank_line();scanner_show()
        if before:
            blank_line();_status('','The password is new. Change it on every scanner and printer.','warning')
            print('  If Windows asks for it again and again, remove its old connection there:');blank_line()
            command_block(f'net use \\\\{base.HOST}\\{module.SHARE} /delete')
        return
    _status('','Scanners can save to this server','success');blank_line();scanner_show()

def scanner_off():
    config=setup_config.load()
    if SCANNER in extras.chosen(config):
        with backup_manager.operation_lock():_take_away(config,_scanner(),True)
        history.add('scanner.off')
    _status('','Scanners cannot save to this server any more. The documents in Paperless stay','success')

def _failed(action,*arguments,service='paperless'):
    """One sentence instead of a trace."""
    try:action(*arguments)
    except subprocess.CalledProcessError:base.abort('That did not work. The log says why:','mlsk logs '+service)
    except RuntimeError as error:base.abort(str(error))

def _setup_extra(q):
    q.add_argument('action',nargs='?',choices=['add','remove']);q.add_argument('name',nargs='?')

@registry.command('extra',also=('extras','install','add'),docker=True, setup=_setup_extra, rows=[('ACCOUNTS AND SERVICES', 340, 'mlsk extra', 'Shows the extras'), ('ACCOUNTS AND SERVICES', 341, 'sudo mlsk extra add NAME', 'Adds one'), ('ACCOUNTS AND SERVICES', 342, 'sudo mlsk extra remove NAME', 'Removes one')])
def _run_extra(a):
    if not a.action:return show()
    base.require_root()
    if not sys.stdin.isatty():base.abort('Run this in an interactive terminal:',f'sudo mlsk extra {a.action} NAME')
    _failed(add if a.action=='add' else remove,a.name,service=(a.name or 'SERVICE').lower())

def _setup_scanner(q):q.add_argument('action',nargs='?',choices=['on','off'])

@registry.command('scanner', docker=True, setup=_setup_scanner, rows=[('ACCOUNTS AND SERVICES', 343, 'mlsk scanner', 'Shows the address of the folder for scanners, the user name and where the password is'), ('ACCOUNTS AND SERVICES', 344, 'sudo mlsk scanner on|off', 'A folder in your network where scanners save documents for Paperless')])
def _run_scanner(a):
    if a.action:base.require_root()
    if a.action=='on':return _failed(scanner_on)
    if a.action=='off':return _failed(scanner_off)
    if SCANNER not in extras.chosen(setup_config.load()):base.abort('The folder for scanners is off. Turn it on with:','sudo mlsk scanner on')
    scanner_show()

@registry.command('extras-start', internal=True)
def _run_extras_start(a):
    """Step 6 of the installation: the extras that the person chose."""
    for name in extras.chosen(setup_config.load()):services.start(name,show_address=False)
