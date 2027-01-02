"""mlsk ssh: who signs in to this server, with a key each (src/ssh_access.py). These accounts have nothing to do with `mlsk people`."""
import contextlib, json, os, platform, re, sys, time
from terminal_format import Progress, blank_line, columns, command_block as _commands, display_width, format_time, heading as _heading, status as _status
from terminal_format import literal, output as print
import access
import acting
import catalogue
import changes_report
import history
import interaction
import notifications
import service_password
import setup_config
import ssh_access
import cli.base as base
import cli.password as passwords
import cli.registry as registry

EVERY=2  # seconds between two looks at the log of SSH
HINT=60  # after so many seconds of waiting it says what can be wrong
USUAL='id_ed25519'  # the file that ssh makes and finds by itself
TAKEN=('config','known_hosts','authorized_keys','environment','rc')  # files of ssh in the same folder

def _menu(*labels):
    """The position of the choice, from 0."""
    blank_line()
    for number,label in enumerate(labels,1):print(f'  [{number}] {label}')
    blank_line()
    picked=int(interaction.choice(tuple(str(n) for n in range(1,len(labels)+1))))-1
    blank_line()
    return picked

def _sign_in(account):
    port=ssh_access.port()
    return f'ssh {account}@{catalogue.HOST}' if port==22 else f'ssh -p {port} {account}@{catalogue.HOST}'

def _drop_typed():
    """A private key has many lines. The rest of them must not answer the next questions."""
    with contextlib.suppress(Exception):
        import termios
        time.sleep(0.3);termios.tcflush(sys.stdin.fileno(),termios.TCIFLUSH)

def _ask_key(what,state,account=None,name=''):
    """A public key that nobody else uses."""
    while True:
        value=interaction.ask(what)
        try:key=ssh_access.read_key(value)
        except ssh_access.Refused as error:
            if 'PRIVATE KEY' in value:_drop_typed()
            interaction.reject('The key',str(error));continue
        owner=ssh_access.key_owner(key,state)
        listed=ssh_access.find(state,account) if account else None
        if not owner or listed and listed['name']==owner:return key
        interaction.reject('The key',f'{owner} uses this key. Everybody needs a key of their own')
        _second_key(ssh_access.account_name(account or name) or 'second')

def _on_the_computer(windows,others=None):
    """The same command for each kind of computer. Never wrapped: half of a command does something else. FOLDER is where ssh keeps its keys."""
    literal('Windows       '+windows.replace('FOLDER','$env:USERPROFILE\\.ssh\\',1),'macOS, Linux  '+(others or windows).replace('FOLDER','~/.ssh/',1),indent='    ');blank_line()

def _second_key(name):
    """Two people, or two keys, on one computer."""
    blank_line();print('  Two people on one computer? Make a second key:');blank_line()
    _on_the_computer('ssh-keygen -t ed25519 -f FOLDER'+name)

def _wrong_name(value):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,49}',value):return 'only letters from a to z, digits, dots, dashes and underscores'
    if value.lower().endswith('.pub'):return 'without .pub, ssh adds that to the public part'
    if value.lower() in TAKEN:return 'ssh uses this name for another file'

def _ask_file(indent,computer):
    """The name of the key file, or '' for the usual one (139)."""
    print(indent+f'Useful when more people share {computer}.')
    print(indent+'Press Enter for the usual name, then ssh finds the key by itself.');blank_line()
    name=interaction.ask('Name',optional=True,check=_wrong_name);blank_line()
    return '' if name==USUAL else name

def _make_key(name):
    if name:_on_the_computer('ssh-keygen -t ed25519 -f FOLDER'+name)
    else:_commands('ssh-keygen -t ed25519');blank_line()

def _show_public_part(name):
    _on_the_computer(f'type FOLDER{name or USUAL}.pub',f'cat FOLDER{name or USUAL}.pub')

def _show_sign_in(account,name):
    """ssh looks for the usual name only."""
    if name:_on_the_computer(_sign_in(account).replace('ssh ','ssh -i FOLDER'+name+' ',1))
    else:_commands(_sign_in(account));blank_line()

def _how_to_make_a_key(account):
    """Returns the name of the file."""
    print(f'  1. Choose a name for the key file, for example {account}.')
    name=_ask_file('     ','this computer')
    print('  2. On your computer, open a terminal and run:');blank_line()
    _make_key(name)
    if not name:print('     Press Enter when it asks for the file.')
    print('     Enter a passphrase, so a stolen file is not enough. It is not shown while you type.')
    print('     If it asks whether to overwrite a key, answer n and use the one you have.');blank_line()
    print('  3. Show the public key and copy the whole line:');blank_line()
    _show_public_part(name)
    return name

def _wait(account,since):
    """Until somebody signs in with the key: `key`, `late` when the old settings came back first, or `stopped`."""
    started,told=time.time(),False
    try:
        with Progress('Waiting for the sign-in') as progress:
            while True:
                if ssh_access.signed_in(account,since)=='key':
                    progress.clear();return 'key'
                if not ssh_access.is_on():
                    progress.clear();return 'late'
                if not told and time.time()-started>HINT:
                    progress.clear();told=True
                    print('  Nothing yet. Use the computer where you made the key, and the same user there.')
                time.sleep(EVERY)
    except KeyboardInterrupt:
        blank_line();return 'stopped'

def _need_ssh():
    if not ssh_access.installed():base.abort('There is no SSH server here. Install it first:','sudo apt install openssh-server')

def _need_terminal(command):
    if not sys.stdin.isatty():base.abort('Run this in an interactive terminal:',command)

def _tidy():
    """What a trial left behind when nobody answered."""
    if ssh_access.overdue() and ssh_access.go_back():history.add('ssh.back',by=dict(history.SERVER))

def after_a_start():
    """A restart during a trial also ends its timer. The checks of the server look too, and never fail because of it."""
    if os.geteuid()!=0:return
    with contextlib.suppress(OSError,RuntimeError,ValueError):
        _tidy()
        if ssh_access.is_on():ssh_access.last_sign_ins()

def setup():
    account=acting.person()
    if not account:base.abort('Sign in with your own account first, not as root.')
    _heading('SAFE SSH')
    if ssh_access.is_on():
        _status('','It is on already. Only the people in mlsk ssh can sign in, with their keys','success')
        blank_line();print('  Another person, or another key:');blank_line();_commands('mlsk ssh add NAME');return
    print('  From now on you sign in with a key instead of a password.')
    print('  The key is a file on your computer. Nobody can guess it.');blank_line()
    state=ssh_access.load();there=ssh_access.keys(account)
    key,file=None,''
    if not there or _menu(f'Use the key that {account} has here already' if len(there)==1 else f'Use one of the {len(there)} keys that {account} has here already','Add a new key')==1:
        file=_how_to_make_a_key(account)
        key=_ask_key('Paste it here',state,account);blank_line()
        ssh_access.add_key(account,key)
    ssh_access.first_user(account)
    state=ssh_access.load();locked=ssh_access.others(state)
    print(('  4. ' if key else '  ')+'Turn it on. After that only these can sign in:  '+', '.join(user['account'] for user in state['users']))
    left='     ' if key else '  '
    if locked:print(left+'Not any more:  '+', '.join(locked))
    print(left+'Passwords and root are off.')
    print(left+'Lost the key? Sign in with a monitor and keyboard on the server.')
    if _menu('Turn it on','Cancel')==1:
        print('  Nothing was changed, you still sign in as before.');return
    since=time.time()
    try:ssh_access.turn_on()
    except ssh_access.Refused as error:base.abort(str(error))
    _status('','It is on. Keep this window open, and in a new window on your computer sign in:','success');blank_line()
    _show_sign_in(account,file)
    print('  Without a sign-in it goes back by itself in 5 minutes. Ctrl+C goes back now.')
    how=_wait(account,since)
    if how=='key' and ssh_access.keep():
        history.add('ssh.on');_report()
        blank_line();_status('',f'{account} signed in with the key','success')
        _status('','SSH is safe now','success');return
    ssh_access.go_back()
    _status('','The old settings are back, you sign in as before. '+('Nobody signed in with the key for 5 minutes. ' if how!='stopped' else '')+'Start again with:','warning')
    blank_line();_commands('mlsk ssh setup');raise SystemExit(1)

def _report():
    """The file with everything that melSanKel changed says it at once."""
    with contextlib.suppress(OSError,RuntimeError,ValueError,KeyError):changes_report.again(base.load_setup())

def _find(state,name):
    user=ssh_access.find(state,name)
    if not user:base.abort(f'{name} is not there. The names are: '+', '.join(one['name'] for one in state['users']) if state['users'] else 'Nobody is on the list yet. Start with:',*([] if state['users'] else ['mlsk ssh setup']))
    return user

def _tell(user):
    """On the phone, so somebody new whom nobody expected is noticed. Without a channel that answers, the work is still done."""
    try:notifications.notify('warning','New SSH user on '+platform.node(),f"{user['name']}, added by {history.actor()['name']}. Controls the whole server.\nNot expected? Check it on the server: mlsk ssh",strict=False)
    except (OSError,RuntimeError,ValueError,KeyError):pass

def add(name):
    if not ssh_access.is_on() or ssh_access.load()['trial']:base.abort('Make SSH safe first:','mlsk ssh setup')
    state=ssh_access.load();user=ssh_access.find(state,name)
    if user:
        print(f"  {user['name']} is on the list. This adds one more key, for example for another computer.");blank_line()
        key=_ask_key(f"Paste the public key of {user['name']}",state,user['account']);blank_line()
        if not ssh_access.add_key(user['account'],key):
            print('  This key is there already. Nothing was changed.');return
        history.add('ssh.key_added',name=user['name'],id=user['id'])
        _status('',f"{user['name']} can sign in with this key too",'success');return
    _status('',f'{name} will control the whole server, also all files and passwords on it.','warning')
    if _menu(f'Yes, add {name}','Cancel')==1:
        print('  Nothing was changed.');return
    print(f'  Choose a name for the key file, for example {ssh_access.account_name(name) or "office"}.')
    file=_ask_file('  ','a computer')
    print(f'  {name} makes the key on their own computer:');blank_line()
    _make_key(file)
    print('  If it asks whether to overwrite a key, answer n and use the one that is there.')
    print(f'  Then {name} shows the public part and sends you the whole line:');blank_line()
    _show_public_part(file)
    key=_ask_key(f'Paste the public key of {name}',state,name=name);blank_line()
    try:user,password=ssh_access.add_user(name,key)
    except ssh_access.Refused as error:base.abort(str(error))
    history.add('ssh.user_added',name=user['name'],id=user['id']);_tell(user)
    _report()
    _status('',f'{name} can sign in:','success');blank_line();_show_sign_in(user['account'],file)
    if not file:print('  If the key has a name of its own:  '+_sign_in(user['account']).replace('ssh ','ssh -i FILE ',1));blank_line()
    if not password:
        print('  The account was here already, so it keeps its password for sudo.');return
    print('  First password for sudo:  '+password)
    print(f'  Give it to {name} in person. It is not saved anywhere.')
    print(f'  At the first sign-in the server asks for a new one and closes the window. Then {name} signs in again.')

def _new_passwords(user):
    """Whoever controlled the server knows its passwords. melSanKel uses them too, so it changes them itself."""
    modules=service_password.modules({app['slug'] for app in base.apps()})
    if not modules:return
    names=[module.LABEL for module in modules]
    blank_line();_status('',f"{user['name']} could see every password on this server.",'warning')
    blank_line();print('  New passwords for '+' and '.join(', '.join(names).rsplit(', ',1))+'?')
    if _menu('Change them now (recommended)','I will do it myself')==1 or passwords.change_and_save(modules) is None:
        print('  Do it soon, and only with these commands, because melSanKel uses the passwords too:');blank_line()
        _commands(*(f'mlsk password change {module.ID}' for module in modules))

def remove(name):
    state=ssh_access.load();user=_find(state,name);account=user['account']
    found=ssh_access.keys(account) if ssh_access.exists(account) else []
    if len(found)>1:
        print(f"  {user['name']} has {len(found)} keys. What goes?")
        picked=_menu('All access of '+user['name'],*(f"Only the key {key['comment'] or key['fingerprint'][:20]}" for key in found),'Cancel')
        if picked==len(found)+1:
            print('  Nothing was changed.');return
        if picked:
            ssh_access.remove_key(user,found[picked-1]['fingerprint'])
            history.add('ssh.key_removed',name=user['name'],id=user['id'])
            _status('',f"This key does not open the account of {user['name']} any more",'success')
            print('  A window that is open now stays open until it is closed.');return
    if account==acting.person():base.abort('You cannot remove yourself. Another person in mlsk ssh has to do this.')
    if len(state['users'])==1:base.abort(f"{user['name']} is the only one who can sign in. Add somebody else first:",'mlsk ssh add NAME')
    main=account==catalogue.USER
    print(f"  {user['name']} cannot sign in any more, and open windows are closed at once. The files stay.")
    if main:print('  melSanKel itself goes on working with this account.')
    if _menu(f"Yes, remove {user['name']}",'Cancel')==1:
        print('  Nothing was changed.');return
    ssh_access.remove_user(user,main)
    history.add('ssh.user_removed',name=user['name'],id=user['id'])
    _status('',f"{user['name']} can no longer sign in with SSH",'success')
    _report();_new_passwords(user)
    for way in access.chosen(setup_config.load()):
        if hasattr(way,'LEAVES'):
            text,address=way.LEAVES
            blank_line();print('  '+text.format(who=user['name']));blank_line();_commands(address)

def _users(state):
    if not state['users']:
        print('  Nobody is on the list yet. Start with:');blank_line();_commands('mlsk ssh setup');return
    seen=ssh_access.last_sign_ins();rows=[]
    for user in state['users']:
        n=len(ssh_access.keys(user['account'])) if ssh_access.exists(user['account']) else 0
        when=seen.get(user['account'])
        rows.append((user['name'],'' if user['name']==user['account'] else user['account'],'1 key' if n==1 else f'{n} keys',
                     'last sign-in '+format_time(when) if when else 'no sign-in seen'))
    used=[index for index in range(3) if any(row[index] for row in rows)]
    width={index:max(display_width(row[index]) for row in rows) for index in used}
    columns([('  '.join(row[index]+' '*(width[index]-display_width(row[index])) for index in used),row[3]) for row in rows])

def show():
    _heading('SSH');state=ssh_access.load()
    if not ssh_access.is_on():
        _status('','Everybody with a password of this server can sign in. Make it safe:','warning')
        blank_line();_commands('mlsk ssh setup');return
    columns([('Sign-in','only with a key'),('root','off')]);blank_line()
    print('  Who can sign in, and controls the whole server:');blank_line();_users(state);blank_line()
    columns([('Somebody else, or one more key:','mlsk ssh add NAME'),('Take the access away:','mlsk ssh remove NAME')])

def _setup(q):
    q.add_argument('action',nargs='?',choices=['setup','add','remove']);q.add_argument('name',nargs='*')
    q.add_argument('--json',action='store_true')

@registry.command('ssh',also=('users','user','login','keys','key','root','admin'),setup=_setup,rows=[('ACCOUNTS AND SERVICES',351,'mlsk ssh','Who can sign in to this server with SSH, and whether it is safe'),
                                           ('ACCOUNTS AND SERVICES',352,'mlsk ssh setup','Sign in with a key. Passwords and root are turned off'),
                                           ('ACCOUNTS AND SERVICES',354,'mlsk ssh add NAME','A new administrator of the server, or one more key'),
                                           ('ACCOUNTS AND SERVICES',355,'mlsk ssh remove NAME','Takes the access to the server away, the files stay')])
def _run_ssh(a):
    base.require_root();_need_ssh();_tidy()
    if a.json:
        sys.stdout.write(json.dumps(ssh_access.as_data(),indent=2,ensure_ascii=False)+'\n');return
    if a.action is None:return show()
    name=' '.join(' '.join(a.name).split())
    _need_terminal('mlsk ssh '+' '.join(filter(None,(a.action,name))))
    if a.action=='setup':return setup()
    if not name:base.abort('Say who, for example:',f'mlsk ssh {a.action} Ana')
    if len(name)>60 or not name.isprintable():base.abort('The name is too long or has signs that cannot be shown.')
    (add if a.action=='add' else remove)(name)

@registry.command('ssh-back',internal=True)
def _run_back(a):
    """Started by the timer of a trial, after it deleted our file."""
    base.require_root();_tidy()
