"""Shared state and helpers of the mlsk commands: the data folder, running commands, Compose."""
import contextlib, datetime, difflib, json, os, subprocess, sys
from pathlib import Path
from terminal_format import Progress, after_input, blank_line, grid, status as _status
from terminal_format import output as print, command_block as _commands
import catalogue
import compose_files
import pull_problem
from catalogue import read_env, write_env
from setup_config import load as load_setup

PROGRAM=Path(__file__).resolve().parents[1]/'labctl.py'  # what /usr/local/bin/mlsk runs

HOST = DOMAIN = WILDCARD = ""

def apply_runtime():
    """Apply locally stored settings before any Docker or network operation."""
    global HOST, DOMAIN, WILDCARD, ROOT
    cfg=load_setup()
    from host_storage import verify as verify_storage
    verify_storage(cfg)
    catalogue.configure(cfg)
    HOST, DOMAIN = catalogue.HOST, catalogue.DOMAIN
    WILDCARD = "*." + DOMAIN
    ROOT = Path(cfg["paths"]["stacks_dir"]).resolve()

ROOT=Path(os.environ.get('RPI_LAB_ROOT','/opt/stacks')).resolve()

def run(args,check=True,**kw):
    return subprocess.run([str(x) for x in args],check=check,**kw)

# What the person reads while a Compose command runs, and when it is done. {} is the name of the service.
TASK_TEXT={'up':('Starting {}','{} is running'),'start':('Starting {}','{} is running'),'stop':('Stopping {}','{} stopped'),
           'pull':('Downloading the images of {}','The images of {} are downloaded'),
           'down':('Removing the containers of {}','The containers of {} are removed')}

# Inside service_list; or the installation has written the title and every mlsk command adds its line (step 7).
IN_LIST=os.environ.get('MLSK_SERVICE_LIST')=='1'
_LISTED=IN_LIST
_MERGED=False  # inside one_line

@contextlib.contextmanager
def service_list(title):
    """`Stopping services ...` once, and below it one line with only the name for every service that is started or stopped."""
    global _LISTED
    if IN_LIST:
        yield;return
    blank_line();print('  '+title+' ...',flush=True)
    before,_LISTED=_LISTED,True
    try:yield
    finally:
        _LISTED=before;blank_line()

@contextlib.contextmanager
def one_line(doing,done,listed=False):
    """Several commands for one service that the person sees as one line. `listed`: others stand below it, each with its time."""
    global _MERGED
    with Progress(doing) as progress:
        before,_MERGED,progress.listed=_MERGED,True,_LISTED or listed
        try:yield
        finally:_MERGED=before
        progress.done(True,done)

@contextlib.contextmanager
def no_line(doing):
    """A part of a step that leaves nothing on the screen, only `doing` while it runs."""
    global _MERGED
    with Progress(doing) as progress:
        before,_MERGED=_MERGED,True
        try:yield
        finally:_MERGED=before
        progress.clear()

def task(args,doing,done=None):
    """Run a command as one line: `doing` with a running clock, then `done` with the time it took. Its output is hidden unless it fails."""
    progress=contextlib.nullcontext() if _MERGED else Progress(doing)
    with progress:
        result=subprocess.run([str(x) for x in args],capture_output=True,text=True)
        if not _MERGED and not result.returncode:progress.listed=_LISTED;progress.done(True,done or doing)
    log=ROOT/'_lab/operations.log'
    fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
    if os.geteuid()==0:os.fchown(fd,catalogue.USER_UID,catalogue.USER_GID)
    with os.fdopen(fd,'w') as stream:stream.write(result.stdout+result.stderr)
    if result.returncode:
        detail='\n'.join((result.stdout+result.stderr).splitlines()[-20:])
        if pull_problem.limited(detail):detail=pull_problem.LIMIT
        raise RuntimeError(doing+' failed.\n'+detail)
    return result

def _operations_log(text):
    """One line in the operations log (`_lab/operations.log`, as `task` writes it); never raises."""
    try:
        fd=os.open(ROOT/'_lab/operations.log',os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600)
        if os.geteuid()==0:os.fchown(fd,catalogue.USER_UID,catalogue.USER_GID)
        with os.fdopen(fd,'w') as stream:stream.write(datetime.datetime.now().isoformat(timespec='seconds')+' '+text+'\n')
    except OSError:pass

def apps():return json.loads((ROOT/'_lab/apps.json').read_text())

def abort(message,*commands):
    _status('✗',message,'error',file=sys.stderr)
    if commands:
        print(file=sys.stderr)
        _commands(*commands,file=sys.stderr)
    raise SystemExit(1)

def app(slug):
    for a in apps():
        if a['slug']==slug:return a
    unknown_service(slug)

def unknown_service(slug):
    """Stop with the names that the commands know: `mlsk list` shows What's Up Docker, the command wants wud."""
    known={a['slug']:a['name'] for a in apps()}
    called={**{name.lower():found for found,name in known.items()},**{found:found for found in known}}
    near=difflib.get_close_matches(slug.lower(),list(called),n=1,cutoff=0.6)
    _status('✗',f"There is no service '{slug}'."+(f' Did you mean {called[near[0]]}?' if near else '')+' The names are:','error',file=sys.stderr)
    blank_line(file=sys.stderr);grid(sorted(known),file=sys.stderr);blank_line(file=sys.stderr)
    raise SystemExit(1)

def require_deployed(slug):
    """A saved or prepared user application is never started by the service commands."""
    import app_registry
    for entry in apps():
        if entry['slug']==slug and app_registry.is_user_app(entry) and entry['deployment']!='deployed':
            abort(entry['name']+' was added, but never started. Start it with:','sudo mlsk app deploy '+slug)

def compose_command(slug,*args):
    import app_registry
    # A user application is one Compose project named after its folder, with the managed layer last.
    project=['--project-name',app_registry.project_name(slug)] if app_registry.is_user_app(app(slug)) else []
    return [str(value) for value in ('docker','compose',*project,*compose_files.arguments(ROOT/slug,include_managed=True),*args)]

def compose(slug,*args,**kw):
    entry=app(slug)
    argv=compose_command(slug,*args)
    commands=[value for value in args if value in TASK_TEXT]
    if commands and not kw and not any(value in args for value in ('run','exec','logs')):
        doing,done=(text.format(entry['name']) for text in TASK_TEXT[commands[0]])
        return task(argv,doing,entry['name'] if _LISTED and commands[0] in ('up','start','stop') else done)
    return run(argv,**kw)

def env_update(slug,updates):
    p=ROOT/slug/'.env';e=read_env(p);e.update(updates)
    tmp=p.with_name('.env.tmp');tmp.unlink(missing_ok=True);write_env(tmp,e)
    st=p.stat();os.chmod(tmp,0o600)
    if os.geteuid()==0:os.chown(tmp,st.st_uid,st.st_gid)
    tmp.replace(p)

def save_in_vaultwarden(what='The password'):
    """Ask for the Vaultwarden login now and save the new password there. Returns False when that did not happen, and then says how to do it later.

    `mlsk vault sync` runs as the regular user: the CLI of Vaultwarden keeps its data in that home folder and refuses root."""
    done=False
    if sys.stdin.isatty():
        # It starts with a blank line of its own, and what it writes last is not blank.
        sys.stdout.flush()
        user=['sudo','-H','-u',catalogue.USER] if os.geteuid()==0 else []
        with contextlib.suppress(KeyboardInterrupt):  # Ctrl+C stops only the question, the password is on the server already
            done=subprocess.run([*user,'/usr/local/bin/mlsk','vault','sync']).returncode==0
        after_input()
    if not done:
        blank_line();_status('',what+' is not in Vaultwarden yet. Save it with:','warning')
        blank_line();_commands('mlsk vault sync')
    return done

def require_root():
    if os.geteuid()!=0:raise SystemExit('This command changes protected files. Run with sudo.')

def network():
    q=subprocess.run(['docker','network','inspect','mlsk_lab'],capture_output=True)
    if not q.returncode:
        label=run(['docker','network','inspect','mlsk_lab','--format',
                   '{{index .Labels "io.melsankel.managed"}}'],
                   capture_output=True,text=True).stdout.strip()
        if label!='true':
            raise RuntimeError('Docker network mlsk_lab is not managed by melSanKel.')
    if q.returncode:
        if os.geteuid() != 0:
            raise RuntimeError('The Docker network of melSanKel is missing. Run bash install.sh continue to create it.')
        from change_journal import record_network
        record_network('mlsk_lab', 'planned')
        run(['docker','network','create','--label','io.melsankel.managed=true','mlsk_lab'],stdout=subprocess.DEVNULL)
        record_network('mlsk_lab', 'applied')
