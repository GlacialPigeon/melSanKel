"""mlsk access: how the services are reached from outside, and adding another way later."""
import os, subprocess, sys
from terminal_format import blank_line, columns, heading as _heading, status as _status
from terminal_format import output as print
import access as ways
import events
import interaction
import release
import setup_config
import cli.registry as registry
import cli.base as base

def _set_up(way):
    """Runs the scripts of the clone, as the installation does. They skip what is finished."""
    clone=events.clone_root()
    script=clone/'scripts/access.sh' if clone else None
    if not script or not script.is_file():
        base.abort('The folder of the installation was not found. Get it again, then run mlsk access once more:','git clone '+release.REPOSITORY)
    code=subprocess.run(['bash',str(script),str(clone)]).returncode
    if code:raise SystemExit(code)
    _status('',f'Your services can be reached from outside with {way.LABEL}','success')

def show():
    config=setup_config.load()
    used=ways.chosen(config)
    others=[way for way in ways.offered(config['domain']['provider']) if way not in used]
    _heading('ACCESS FROM OUTSIDE')
    if used:columns([(way.LABEL,'on') for way in used])
    else:print('  Your services work only in this network.')
    blank_line()
    labels=[*(f'Set up {way.LABEL} again' for way in used),*(f'Add {way.LABEL}' for way in others),'Change nothing']
    for number,label in enumerate(labels,1):
        print(f'  [{number}] {label}')
        if len(used)<number<=len(used)+len(others):
            for line in others[number-1-len(used)].NOTE.split('\n'):print('      '+line)
    blank_line()
    try:selected=int(interaction.choice(tuple(str(n) for n in range(1,len(labels)+1))))
    except EOFError:return
    if selected==len(labels):return
    way=[*used,*others][selected-1]
    if way in others:
        config['access']={'outside':ways.with_added(ways.saved(config),way.ID)}
        setup_config.save(setup_config.config_path(),config,replace=True)
    blank_line()
    _set_up(way)

@registry.command('access-way', internal=True, setup=lambda q: q.add_argument('name'))
def _run_access_way(a):
    """The part of scripts/access-NAME.sh that is written in Python."""
    next(way for way in ways.chosen(setup_config.load()) if way.ID==a.name).step()

@registry.command('access', rows=[('GET STARTED', 45, 'mlsk access', 'Reach your services from outside: what is on, and adding Cloudflare or Tailscale')])
def _run_access(a):
    if not sys.stdin.isatty():base.abort('Run this in an interactive terminal:','mlsk access')
    if os.geteuid()==0:base.abort('Run it without sudo, it asks for it where it is needed:','mlsk access')
    show()
