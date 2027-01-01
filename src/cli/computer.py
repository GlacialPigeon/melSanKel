"""mlsk computer: the Windows computers that UrBackup backs up."""
import re, secrets, time, urllib.parse
from terminal_format import format_age, blank_line, columns, command_block, heading as _heading, status as _status, web_address
from terminal_format import output as print
import history
import interaction
import plugins
import cli.registry as registry
import cli.base as base
import cli.services as services

SERVICE='urbackup'
NAME=re.compile(r'[^\W_][\w .-]{0,62}')

def _module():return plugins.get('services',SERVICE)

def _ready():
    if SERVICE not in {app['slug'] for app in base.apps()}:base.abort('UrBackup is not installed. Add it with:','sudo mlsk extra add urbackup')
    if not services.is_running(SERVICE):base.abort('UrBackup is not running. Start it first:','mlsk start urbackup')

def _find(items,name):return next((item for item in items if item['name'].casefold()==name.casefold()),None)

def show():
    module=_module();now=time.time();known=module.listed(base.ROOT)
    _heading('COMPUTERS')
    rows=[]
    for item in sorted(module.api(base.ROOT).computers(),key=lambda item:item['name'].casefold()):
        text='removed, its backups are kept' if known.get(item['name'],{}).get('kept') else _last(item,now)
        if item.get('processes') and not known.get(item['name'],{}).get('kept'):text+=', a backup is running'
        rows.append((item['name'],text))
    if rows:columns(rows)
    else:print('  There are no computers yet.')
    blank_line();print('  Add one:');blank_line();command_block('mlsk computer add')
    # UrBackup writes about such a computer only in a log that is off, so it cannot be named here (131).
    blank_line();print('  Does the program on a computer say "Unknown client"? It belongs to another server. Add the computer here and follow the steps.')

def _name_problem(text):
    return None if NAME.fullmatch(text) else 'letters, numbers, spaces, dots and dashes are allowed, at most 63.'

def _last(item,now):
    last=max(int(item.get('lastbackup') or 0),int(item.get('lastbackup_image') or 0))
    return f'last backup {format_age(now-last)}' if last else 'no backup yet'

def _go_on(*labels):
    for number,label in enumerate(labels,1):print(f'  [{number}] {label}')
    blank_line()
    chosen=interaction.choice(('1','2'));blank_line()
    if chosen=='2':print('  Nothing was changed.')
    return chosen=='1'

def _link(number,key):
    query=urllib.parse.urlencode({'a':'download_client','clientid':number,'authkey':key,'os':'windows'})
    return base.app(SERVICE)['url'].rstrip('/')+'/x?'+query

def add(name=None):
    module=_module()
    if name and _name_problem(name):base.abort('Name of the computer: '+_name_problem(name))
    name=name or interaction.ask('name of the computer',check=_name_problem)
    blank_line()
    api=module.api(base.ROOT);known=module.listed(base.ROOT);there=_find(api.computers(),name);leaving=None if there else _find(api.leaving(),name)
    backed_up=bool(there) and not known.get(there['name'],{}).get('kept')
    if leaving:
        print(f"  {leaving['name']} is being removed, its backups are deleted during the night.");blank_line()
        if not _go_on('Keep it and its backups, and back it up again','Cancel'):return
    elif backed_up:
        print(f"  {there['name']} is on the list already, {_last(there,time.time())}.")
        print('  With a new link the program that is on it now stops working.');blank_line()
        if not _go_on('Make a new link','Cancel'):return
    with base.no_line('Waiting for the program for the computers'):
        ready=module.program_ready(base.ROOT)
    if not ready:base.abort('UrBackup has not downloaded the program for the computers yet. Check the internet connection, then try again.')
    if leaving:api.keep(leaving['id']);there=leaving
    if there:
        # A new key, so an old copy of the program is of no use.
        name,number,key=there['name'],there['id'],secrets.token_hex(10)
        api.change_computer(number,internet_authkey=key)
    else:
        made=api.add(name)
        if not made:base.abort(f'UrBackup did not add {name}. Look at:','mlsk logs urbackup')
        number,key=made
    known[name]={'added':int(time.time())}
    module.save_list(base.ROOT,known)
    if not backed_up:history.add('computer.added',name=name)
    _status('',f'{name} can be backed up now','success');blank_line()
    print('  On that computer:');blank_line()
    # The program takes new settings only when it has none of its own, and the removal in Windows deletes them (133).
    print('  1. If UrBackup is installed there already, uninstall it first. Otherwise it stays with its old server.')
    print('  2. Open this address and install the program:');blank_line()
    command_block(_link(number,key),indent='     ')
    blank_line();print('  3. The first backup starts by itself. It can take hours.')
    blank_line()
    if base.read_env(base.ROOT/SERVICE/'.env').get('BACKUP_PLACE')!=module.SERVER:
        print('  It backs up the files of the users (C:\\Users) and once a week the whole disk C, so you can bring back Windows too.')
    else:print('  It backs up the files of the users (C:\\Users). The disk of this server has no room for the whole disk C.')
    print('  Advanced settings, such as additional folders, can only be changed on the website, not here or in the program on the computer:')
    web_address(base.app(SERVICE)['url'])

def remove(name=None):
    module=_module();api=module.api(base.ROOT);items=api.computers()
    found=_find(items,name) if name else None
    if not found:base.abort((f"There is no computer '{name}'." if name else 'Which one?')+(' The computers are: '+', '.join(item['name'] for item in items) if items else ' There are no computers yet.'))
    name=found['name']
    _heading('REMOVE '+name.upper())
    print(f'  What happens to the backups of {name}?')
    blank_line();print('  [1] Keep them');print('  [2] Delete them');print('  [3] Cancel');blank_line()
    answer=interaction.choice(('1','2','3'));blank_line()
    if answer=='3':
        print('  Nothing was changed.');return
    known=module.listed(base.ROOT)
    if answer=='1':
        api.change_computer(found['id'],internet_authkey=secrets.token_hex(20))  # it cannot sign in any more
        known[name]={**known.get(name,{}),'kept':True}
        _status('',f'{name} is not backed up any more, its backups are kept','success')
    else:
        api.remove(found['id']);known.pop(name,None)
        _status('',f'{name} is removed, its backups are deleted during the night','success')
    module.save_list(base.ROOT,known)
    history.add('computer.removed',name=name,deleted=answer=='2')
    print('  You can uninstall the program UrBackup on that computer.')

def _setup(q):
    q.add_argument('action',nargs='?',choices=['add','remove']);q.add_argument('name',nargs='*')

@registry.command('computer',also=('computers','urbackup','pc'),docker=True, setup=_setup, rows=[('ACCOUNTS AND SERVICES', 345, 'mlsk computer', 'The Windows computers that are backed up'), ('ACCOUNTS AND SERVICES', 346, 'mlsk computer add NAME', 'Adds one and shows how to install the program on it'), ('ACCOUNTS AND SERVICES', 347, 'mlsk computer remove NAME', 'Removes one')])
def _run_computer(a):
    _ready()
    name=' '.join(a.name).strip() or None
    try:
        if a.action=='add':add(name)
        elif a.action=='remove':remove(name)
        else:show()
    except RuntimeError as error:base.abort(str(error)+'. The log can say why:','mlsk logs urbackup')
