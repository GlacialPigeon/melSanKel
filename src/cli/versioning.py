"""mlsk version, mlsk self-update and the migration step that follows an update (7.1 to 7.3)."""
import os, subprocess
from terminal_format import blank_line, heading as _heading, status as _status
from terminal_format import command_block as _commands, output as print
import cli.registry as registry
import cli.base as base
import events
import formats
import history
import migrations
import release
import self_update

def _describe(clone):
    """` (commit abc1234)` of the clone, or ''."""
    if not clone:return ''
    code,out=self_update.run(['git','-C',clone,'describe','--tags','--always','--dirty'],timeout=10)
    return f' ({out.strip()})' if code==0 and out.strip() else ''

def _saved_formats():
    """The numbers in the files of this installation; empty when there is no installation yet."""
    try:
        import setup_config
        config=setup_config.load(allow_stale=True)
    except (OSError,ValueError,RuntimeError):
        return {}
    return formats.on_disk(base.ROOT,config)

def version(everything=False):
    """The version in one line. The numbers of the stored formats matter only when a file has another one, or when they are asked for."""
    test='' if release.is_compatible_series(release.VERSION) else ', test release'
    print(f'  melSanKel {release.VERSION}{_describe(events.clone_root())}{test}')
    numbers,saved=formats.numbers(),_saved_formats()
    different=[item for item in formats.FORMATS if saved.get(item.key) is not None and saved[item.key]!=numbers[item.key]]
    if different:
        blank_line()
        _status('','Some of your files have another format than this version uses:' if len(different)>1 else 'One of your files has another format than this version uses:','warning')
    if not different and not everything:return
    if everything:
        if test:print('  Before 1.0.0 nothing is promised to work with an earlier release.')
        _heading('STORED FORMATS')
    else:blank_line()
    print(f'  {"":42} {"this version":>12}  {"your files":>10}')
    for item in formats.FORMATS if everything else different:
        have=saved.get(item.key)
        shown='-' if have is None else str(have)
        print(f'  {item.label:42} {numbers[item.key]:>12}  {shown:>10}'+('  ←' if item in different else ''))

def self_update_command(check=False,to=None,allow_incompatible=False):
    clone=events.clone_root()
    problem=self_update.clone_problem(str(clone) if clone else '')
    if problem:base.abort(problem)
    try:
        self_update.fetch(str(clone))
        tags=[line for line in self_update.run(['git','-C',str(clone),'tag','--list'])[1].split() if release.parse(line)]
    except self_update.UpdateError as error:base.abort(str(error))
    if to:
        target=release.tag(to.lstrip('v'))
        if target not in tags:base.abort(f'There is no release {to}.')
    else:target=release.newest(tags,after=release.VERSION)
    if target is None:
        _status('',f'You have the newest release, {release.VERSION}','success');return
    try:target_formats,target_migrations=self_update.formats_of_tag(str(clone),target)
    except self_update.UpdateError as error:base.abort(str(error))
    plan=self_update.decide(release.VERSION,target,{k:v for k,v in _saved_formats().items() if v is not None},target_formats,target_migrations,
                            allow_incompatible=allow_incompatible)
    print(f'  Release {target.lstrip("v")} is available, you have {release.VERSION}.')
    if not plan.allowed:base.abort(plan.reason or 'The update is not possible.')
    if plan.gaps:print('  Some files get a new format that cannot be converted: '+', '.join(f'{k} {a} to {b}' for k,a,b in plan.gaps)+'. You asked to go on anyway.')
    if check:
        blank_line();print('  Update with:');blank_line();_commands('mlsk self-update');return
    if os.geteuid()==0:base.abort('Run it without sudo, the update asks for it where it is needed:','mlsk self-update')
    try:self_update.checkout(str(clone),target)
    except self_update.UpdateError as error:base.abort(str(error))
    _status('',f'melSanKel {target.lstrip("v")} is downloaded','success')
    code=subprocess.run(['bash',str(clone/'install.sh'),'refresh-cli']).returncode
    if code:base.abort('The new release is downloaded, but mlsk still runs the old one. Try again in the folder of melSanKel:','bash install.sh refresh-cli')
    subprocess.run(['sudo','/usr/local/bin/mlsk','internal','migrate'],check=False)
    base.apply_runtime()
    history.add('server.updated',to=target.lstrip('v'),before=release.VERSION)
    _status('',f'melSanKel is updated to {target.lstrip("v")}','success')

def _setup_self_update(q):
    q.add_argument('--check',action='store_true')
    q.add_argument('--to')
    q.add_argument('--allow-incompatible',action='store_true')

def _setup_version(q):
    q.add_argument('--all',action='store_true')

@registry.command('version',setup=_setup_version,runtime=False,rows=[('GET STARTED',55,'mlsk version [--all]','Show the version of melSanKel (--all: also the numbers of the stored formats)')])
def _run_version(a):
    version(a.all)

@registry.command('self-update',setup=_setup_self_update,runtime=False,rows=[('BACKUP AND MAINTENANCE',595,'mlsk self-update [--check]','Update melSanKel to the newest release (--check: only look)')])
def _run_self_update(a):
    self_update_command(a.check,a.to,a.allow_incompatible)

@registry.command('migrate',internal=True)
def _run_migrate(a):
    """After an update: bring the stored formats to the numbers of this version."""
    base.require_root()
    saved={k:v for k,v in _saved_formats().items() if v is not None}
    try:done=migrations.run(base.ROOT,saved,formats.numbers())
    except RuntimeError as error:base.abort(str(error)+' Back up, then install again: bash install.sh uninstall')
    for key,a,b in done:_status('  ✓',f'{key}: format {a} to {b}','success')
    if not done:_status('  ✓','The stored formats are current','success')
    import telegram_bot,telegram_setup
    if telegram_setup.service_installed() and telegram_bot.settings(base.ROOT)['enabled']:telegram_setup.service_control('restart')
