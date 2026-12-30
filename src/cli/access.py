"""mlsk access: how the services are reached from outside, and adding another way later."""
import os, subprocess, sys
from terminal_format import blank_line, columns, heading as _heading, status as _status
from terminal_format import output as print
import access as ways
import events
import history
import homepage_sync
import interaction
import release
import setup_config
import cli.registry as registry
import cli.base as base

def _script(name):
    """A script of the clone, as the installation runs it. (path, clone)"""
    clone=events.clone_root()
    script=clone/'scripts'/name if clone else None
    if not script or not script.is_file():
        base.abort('The folder of the installation was not found. Get it again, then run mlsk access once more:','git clone '+release.REPOSITORY)
    return str(script),str(clone)

def _save(config,outside):
    config['access']={'outside':outside}
    setup_config.save(setup_config.config_path(),config,replace=True)

def _set_up(way,ready=lambda:None):
    """The scripts skip what is finished."""
    code=subprocess.run(['bash',*_script('access.sh'),'',way.ID]).returncode
    if code:raise SystemExit(code)
    ready()
    history.add('access.on',id=way.ID,way=way.LABEL)
    _status('',f'Your services can be reached from outside with {way.LABEL}','success')

def _change(way):
    """What is open, when the way is set up already: no script has anything to do."""
    if way.step():
        history.add('access.on',id=way.ID,way=way.LABEL)
        columns([('Open services',', '.join(way.open_names()) or 'none')])

def _add(config,way):
    """A way that needs no service of its own is in the settings only when it works: the checks look for everything that is there."""
    settings=lambda:_save(config,ways.with_added(ways.saved(config),way.ID))
    if hasattr(way,'publishable'):settings();_set_up(way)
    else:_set_up(way,settings)
    if hasattr(way,'LINK'):homepage_sync.set_link(base.ROOT,way.LINK)

def _turn_off(config,way):
    """First it stops, then the settings and the list of services follow. What is left at the provider is deleted by the person."""
    generate=_script('generate.sh')
    note=way.turn_off()
    _save(config,ways.without(ways.saved(config),way.ID))
    subprocess.run(['sudo','bash',*generate],check=True)
    if hasattr(way,'LINK'):homepage_sync.set_link(base.ROOT,way.LINK,False)
    history.add('access.off',id=way.ID,way=way.LABEL)
    _status('',f'Your services can no longer be reached through {way.LABEL}','success')
    blank_line()
    print(f"  In {way.LABEL}, {way.removal(config['domain']['name'])}.")
    if note:print('  '+note)

def show_nameserver():
    import split_dns
    config=setup_config.load()
    if not ways.uses(config,'tailscale'):base.abort('This is a setting of Tailscale, which is not set up on this server. Add it with:','mlsk access')
    split_dns.guide(config['domain']['name'],config['network']['host_ip'])

def show():
    os.environ['MLSK_ACCESS']='1'  # nothing here pauses an installation, also not in the scripts
    config=setup_config.load()
    used=ways.chosen(config)
    others=[way for way in ways.offered(config['domain']['provider']) if way not in used]
    _heading('ACCESS FROM OUTSIDE')
    if used:
        rows=[(way.LABEL,'on') for way in used]
        names=[name for way in used if hasattr(way,'open_names') for name in way.open_names()]
        columns([*rows,*([('Open services',', '.join(names))] if names else [])])
    else:print('  Your services work only in this network.')
    blank_line()
    actions=[]  # (text, explanation, what it does)
    for way in used:
        if hasattr(way,'open_names') and way.open_names():actions.append((*way.CHANGE,lambda way=way:_change(way)))
        else:actions.append((f'Set up {way.LABEL} again','',lambda way=way:_set_up(way)))
        if hasattr(way,'turn_off'):actions.append((*getattr(way,'OFF',(f'Turn off {way.LABEL}','')),lambda way=way:_turn_off(config,way)))
    actions+=[(f'Add {way.LABEL}',way.NOTE,lambda way=way:_add(config,way)) for way in others]
    actions.append(('Change nothing','',None))
    for number,(label,note,_) in enumerate(actions,1):
        print(f'  [{number}] {label}')
        for line in note.splitlines():print('      '+line)
    blank_line()
    try:selected=int(interaction.choice(tuple(str(n) for n in range(1,len(actions)+1))))
    except EOFError:return
    action=actions[selected-1][2]
    if action:
        blank_line();action()

@registry.command('access-way', internal=True, setup=lambda q: q.add_argument('name'))
def _run_access_way(a):
    """The part of scripts/access-NAME.sh that is written in Python."""
    next(way for way in ways.chosen(setup_config.load()) if way.ID==a.name).step()

def _setup_access(q):
    q.add_argument('topic',nargs='?',choices=['dns'],help='dns: what to do when the services do not open in some other Wi-Fi')

@registry.command('access', setup=_setup_access, rows=[('GET STARTED', 45, 'mlsk access', 'Reach your services from outside: what is on, and adding Cloudflare or Tailscale'),
                                                       ('GET STARTED', 46, 'mlsk access dns', 'When the services do not open in some other Wi-Fi: the nameserver in Tailscale')])
def _run_access(a):
    if not sys.stdin.isatty():base.abort('Run this in an interactive terminal:','mlsk access')
    if os.geteuid()==0:base.abort('Run it without sudo, it asks for it where it is needed:','mlsk access')
    show_nameserver() if a.topic=='dns' else show()
