"""mlsk people: the list of people, one at a time in a menu or all together in a file (src/people.py)."""
import copy, os, shlex, shutil, subprocess, sys, tempfile
from pathlib import Path
from terminal_format import blank_line, columns, command_block as _commands, display_width, heading as _heading, status as _status
from terminal_format import output as print
import choose_person
import interaction
import people
import people_import
import plugins
import cli.registry as registry
import cli.base as base

ROLE_TEXT={'user':('User','Uses the services.'),'it':('IT','Looks after the services that you choose. Does not see the files, documents and passwords of others.'),
           'owner':('Owner','Runs the company. Sees everything that is shared and gets all logins of this server.')}

def _menu(*labels):
    """The position of the choice, from 0."""
    blank_line()
    for number,label in enumerate(labels,1):print(f'  [{number}] {label}')
    blank_line()
    return int(interaction.choice(tuple(str(n) for n in range(1,len(labels)+1))))-1

def _refresh_mail():
    """The list is saved already, and the services still have to hear of it."""
    import cli.mail as mail
    try:mail.refresh()
    except (OSError,RuntimeError,ValueError) as error:_status('',f'Mailpit does not have the new list yet: {error}','warning')

def _refresh_services():
    """A new group gets its folders in the services that have them. The list itself is saved already."""
    try:installed={app['slug'] for app in base.apps()}
    except OSError:installed=set()
    for module in plugins.load('services'):
        if module.ID in installed and hasattr(module,'people_changed'):
            try:
                with base.no_line(f'Changing {module.LABEL}'):module.people_changed(base.ROOT)
            except (OSError,RuntimeError,ValueError) as error:_status('',f'{module.LABEL} does not have the new groups yet: {error}','warning')

def _save(data,done):
    """Saves and says so, or says why not. True when it was saved."""
    try:people.save(base.ROOT,data)
    except people.Problems as problems:
        for found in problems.found:
            _status('',found+('. Make somebody else the owner first' if found=='The list needs an owner' else ''),'error')
        return False
    _refresh_mail();_refresh_services()
    _status('',done,'success')  # what to do next stands above the menu, which follows at once
    return True

def _roles():
    blank_line();print('  What is this person? You can enter more numbers, for example 1 2.');blank_line()
    for number,role in enumerate(people.ROLES,1):
        label,text=ROLE_TEXT[role]
        print(f'  [{number}] {label}\n      {text}')
    blank_line()
    return [people.ROLES[int(n)-1] for n in interaction.choices([str(n) for n in range(1,len(people.ROLES)+1)])]

def _groups(data):
    names=list(data['groups'])
    if not names:return []
    blank_line();print('  Which groups? Enter the numbers, or nothing.');blank_line()
    for number,name in enumerate(names,1):print(f'  [{number}] {name}')
    blank_line()
    return [names[int(n)-1] for n in interaction.choices([str(n) for n in range(1,len(names)+1)],optional=True)]

def _manages(person):
    """What somebody with the role `it` looks after. An owner has the logins of all services."""
    if 'it' not in person['roles'] or 'owner' in person['roles']:
        person.pop('manages',None);return
    try:installed={app['slug'] for app in base.apps()}
    except OSError:installed=set()
    offered=[module for module in people.services_for_it() if module.ID in installed]
    if not offered:return
    now=[module.LABEL for module in offered if module.ID in person.get('manages',[])]
    blank_line();print(f"  Which services may {person['name']} manage? "+('Now: '+', '.join(now) if now else 'Enter the numbers.'));blank_line()
    width=max(display_width(module.LABEL) for module in offered)
    rows=[(module.LABEL+' '*(width-display_width(module.LABEL)+2)+module.FOR_IT[1]).rstrip() for module in offered]+['All of them','None of them']
    for number,row in enumerate(rows,1):print(f'  [{number}] {row}')
    blank_line()
    everything,nothing=str(len(rows)-1),str(len(rows))
    picked=interaction.choices([str(n) for n in range(1,len(rows)+1)],alone=(everything,nothing))
    person['manages']=[module.ID for number,module in enumerate(offered,1) if str(number) in picked or everything in picked]

def _email(data,besides=None):
    taken={person['email'].casefold() for person in data['people'] if person is not besides}
    return interaction.ask('Email address',check=lambda v:people.email_problem(v) or (v+' is on the list already' if v.casefold() in taken else None))

def _full_name():
    return ' '.join(interaction.ask('First and last name, for example Ana Novak',called='Name').split())

def _say_user_name(data,person):
    """The name for the sign-in, as `mlsk people apply` will make it. Without a service that has one, nothing is said."""
    import accounts
    try:where=[module.LABEL for module in accounts.with_accounts({app['slug'] for app in base.apps()})]
    except (OSError,ValueError):return
    if not where:return
    state=accounts.load(base.ROOT);taken={made['user'] for entry in state.values() for made in entry.get('services',{}).values()}
    for other in data['people']:
        if other is person:break
        if not state.get(other['id'],{}).get('services'):taken.add(accounts.user_name(other['name'],other['email'],taken))
    _status('',f"Username for {' and '.join(where)}: {accounts.user_name(person['name'],person['email'],taken)}",'success')

def _add(data):
    person={'id':people.new_id(),'name':_full_name()}
    person['email']=_email(data)
    person['roles']=_roles()
    while not data['people'] and 'owner' not in person['roles']:
        blank_line();_status('','The first person on the list must be an owner','error')
        person['roles']=_roles()
    _manages(person)
    person['groups']=_groups(data)
    blank_line()
    data['people'].append(person)
    if _save(data,person['name']+' is on the list'):_say_user_name(data,person)

def _who(data,question):
    """The chosen person, or None."""
    return choose_person.choose(data['people'],question)

def _change(data):
    person=_who(data,'Who do you want to change?')
    if not person:return
    blank_line();print('  What do you want to change?')
    it='it' in person['roles'] and 'owner' not in person['roles']
    manages=[module.LABEL for module in people.services_for_it() if module.ID in person.get('manages',[])] if it else []
    selected=_menu('Name: '+person['name'],'Email address: '+person['email'],'Roles: '+', '.join(person['roles']),'Groups: '+(', '.join(person['groups']) or 'none'),
                   *(['Manages: '+(', '.join(manages) or 'none')] if it else []),'Go back')
    blank_line()
    if selected==0:person['name']=_full_name()
    elif selected==1:person['email']=_email(data,person)
    elif selected==2:person['roles']=_roles();_manages(person)
    elif selected==3:
        if not data['groups']:
            print('  There is no group yet. Add one first.');return
        person['groups']=_groups(data)
    elif selected==4 and it:_manages(person)
    else:return
    blank_line()
    _save(data,person['name']+' is changed')

def _remove(data):
    person=_who(data,'Who do you want to remove from the list?')
    if not person:return
    blank_line()
    import cli.accounts as accounts
    if accounts.has_accounts(person):
        accounts.run('remove',person['email']);return
    data['people'].remove(person)
    _save(data,person['name']+' is no longer on the list')

LEVELS=(('Only look','view'),('Look and change','edit'),('Look, change and share','manage'),('Nothing, this group does not need it','none'))
SHARE_TEXT=' (recommended)\n      Its people can invite others to a folder, also from other groups.'  # so a project needs no administrator (B47)
AREA_OF={'files':'nextcloud','documents':'paperless','passwords':'vaultwarden'}

def _rights(name):
    """What a group may do, one question for every service that is there."""
    try:installed={app['slug'] for app in base.apps()}
    except OSError:installed=set()
    rights={}
    for area,service in AREA_OF.items():
        if service not in installed:continue
        print(f'  What can {name} do with its shared {area}?')
        labels=[label+(SHARE_TEXT if (area,level)==('files','manage') else '') for label,level in LEVELS]
        rights[area]=LEVELS[_menu(*labels)][1]
        blank_line()
    return rights

def _change_group(data):
    names=list(data['groups'])
    print('  Which group do you want to change?')
    selected=_menu(*names,'Go back')
    if selected==len(names):return
    blank_line()
    data['groups'][names[selected]].update(_rights(names[selected]))
    _save(data,f'The rights of {names[selected]} are changed')

def _add_group(data):
    print('  A group is a team, for example Sales. Its people share a folder in Nextcloud, documents in Paperless and passwords in Vaultwarden.')
    blank_line()
    taken={name.casefold() for name in data['groups']}
    name=' '.join(interaction.ask('Name of the group',check=lambda v:people.group_problem(' '.join(v.split())) or (v+' is on the list already' if v.casefold() in taken else None)).split())
    blank_line()
    data['groups'][name]=_rights(name)
    if _save(data,f'The group {name} is on the list') and data['groups'][name].get('files','none')!='none':print('  Owners can look into the folder of every group.')

def _rename_group(data):
    import cli.accounts as accounts
    names=list(data['groups'])
    print('  Which group gets a new name?')
    selected=_menu(*names,'Go back')
    if selected==len(names):return
    blank_line()
    old=names[selected];taken={name.casefold() for name in names if name!=old}
    new=' '.join(interaction.ask('New name of the group',check=lambda v:people.group_problem(' '.join(v.split())) or (v+' is on the list already' if v.casefold() in taken else None)).split())
    blank_line()
    if new==old:
        print('  Nothing was changed.');return
    try:changed=people.rename_group(data,old,new)
    except people.Problems as problems:
        for found in problems.found:_status('',found,'error')
        return
    accounts.rename_group(people.group_key(data['groups'],old),new)
    if _save(changed,f'{old} is now {new}'):print('  Its folder, documents and passwords stay.')

def _remove_group(data):
    names=list(data['groups'])
    print('  Which group do you want to remove?')
    selected=_menu(*names,'Go back')
    if selected==len(names):return
    blank_line()
    import accounts
    name=names[selected];used=any(name in person['groups'] for person in data['people']) and bool(accounts.load(base.ROOT))
    try:installed={app['slug'] for app in base.apps()}
    except OSError:installed=set()
    stays=[text for module in plugins.load('services') if module.ID in installed and hasattr(module,'group_stays') for text in [module.group_stays(data,name)] if text]
    del data['groups'][name]
    for person in data['people']:person['groups']=[name for name in person['groups'] if name!=names[selected]]
    if _save(data,f'The group {name} is removed. The people stay on the list'):
        for text in stays:print(f'  {text} '+('After mlsk people apply, only owners can open it.' if used else 'Only owners can open it.'))

def _group_menu(data):
    if data['groups']:
        columns([(name,f'{n} person' if n==1 else f'{n} people') for name in data['groups'] for n in [sum(name in person['groups'] for person in data['people'])]])
        actions=(_add_group,_change_group,_rename_group,_remove_group,None)
        selected=_menu('Add a group','Change the rights of a group','Rename a group','Remove a group','Go back')
    else:
        actions=(_add_group,);selected=0
    if actions[selected]:
        blank_line();actions[selected](data)

def _load():
    try:return people.load(base.ROOT)
    except people.Problems as problems:
        for found in problems.found:_status('',found,'error',file=sys.stderr)
        base.abort('The list of people cannot be used like this. Correct it:','mlsk people edit')

def _list(listed):
    """Name, roles, address and groups below each other. In a narrow terminal the address and the groups go on below themselves."""
    def padded(texts):
        width=max(map(display_width,texts))
        return [text+' '*(width-display_width(text)) for text in texts]
    rows=[('Name','Role','Email','Groups' if any(p['groups'] for p in listed) else ''),*((p['name'],', '.join(p['roles']),p['email'],', '.join(p['groups'])) for p in listed)]
    names,roles,addresses,groups=zip(*rows)
    columns([(f'{name}  {role}',f'{address}  {group}'.rstrip()) for name,role,address,group in zip(padded(names),padded(roles),padded(addresses),groups)])

def _accounts_line(data):
    """Above the menu, as long as the accounts are not what the list says."""
    import accounts
    state=accounts.load(base.ROOT)
    try:installed={app['slug'] for app in base.apps()}
    except OSError:installed=set()
    if not accounts.waiting(data,state,installed):return
    blank_line()
    _status('',('The accounts do not match this list yet.' if any(entry['services'] for entry in state.values()) else 'Accounts are not made yet.')
            +' When the list is ready, run: mlsk people apply','warning')

def show():
    while True:
        data=_load()
        _heading('PEOPLE')
        if data['people']:
            many=len(data['people'])>choose_person.FEW
            if many:print('  '+choose_person.counted(data['people'],data['groups']))
            else:_list(data['people'])
            _accounts_line(data)
            actions=(('Add a person',_add),('Change a person',_change),('Remove a person',_remove),('Groups',_group_menu),
                     *([('Show everybody',lambda data:_list(data['people']))] if many else []),('Go back',None))
        else:
            print('  Nobody is on the list yet. The list is optional. Mail and the accounts in Nextcloud, Paperless and Vaultwarden need it.')
            actions=(('Add a person',_add),('Add a group',_add_group),('Go back',None))
        try:
            action=actions[_menu(*(label for label,_ in actions))][1]
            if not action:return
            blank_line();action(copy.deepcopy(data))
        except EOFError:return

def _editor():
    for wanted in (os.environ.get('VISUAL'),os.environ.get('EDITOR'),'nano','vim','vi'):
        if wanted and shutil.which(shlex.split(wanted)[0]):return shlex.split(wanted)
    base.abort('There is no text editor on this server. Install one:','sudo apt install nano')

def edit():
    """The whole list in a text editor. What is wrong is said and can be put right; the list in use changes only when it is right."""
    file,editor=people.path(base.ROOT),_editor()
    before=file.read_text(encoding='utf-8') if file.exists() else people.dump(people.empty())
    fd,name=tempfile.mkstemp(prefix='.people-edit-',suffix='.yaml',dir=file.parent)
    copy_of=Path(name)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:stream.write(before)
        while True:
            subprocess.run([*editor,name],check=True)
            text=copy_of.read_text(encoding='utf-8')
            if text==before:
                print('  Nothing was changed.');return
            try:data=people.parse(text)
            except people.Problems as problems:
                for found in problems.found:_status('',found,'error')
                if _menu('Correct it','Leave the list as it was')==0:continue
                return
            people.save(base.ROOT,data);_refresh_mail();_refresh_services()
            n=len(data['people'])
            _status('','1 person is on the list' if n==1 else f'{n} people are on the list','success')
            if n:print('  The accounts follow with: mlsk people apply')
            return
    except EOFError:return
    finally:copy_of.unlink(missing_ok=True)

WRONG=10  # so many lines of what is wrong are shown

def _wrong(found):
    """What has to be put right in the file, the first lines of it."""
    lines=len({line for line,_ in found if line})
    _status('','Nothing was imported.'+('' if not lines else ' 1 line needs a correction:' if lines==1 else f' {lines} lines need a correction:'),'error')
    blank_line()
    columns([(f'Line {line}' if line else 'File',text) for line,text in found[:WRONG]],indent='    ')
    if len(found)>WRONG:print(f'    and {len(found)-WRONG} more')
    blank_line();print('  Correct the file and import it again.')

def _rights_of(person):
    """What stands beside somebody who gets more than the services."""
    if 'owner' in person['roles']:return person['email']
    chosen=[plugins.get('services',slug).LABEL for slug in person.get('manages',[])]
    return person['email']+'  '+(', '.join(chosen) or 'no services chosen')

def _preview(found):
    """Short for five hundred people too: numbers, and by name only who gets more rights."""
    n=len(found);print('  1 person in the file' if n==1 else f'  {n} people in the file');blank_line()
    rows=[('New',str(len(found.new)))]
    if found.known:rows.append(('Already there',f'{len(found.known)}, not changed'))
    if found.members():rows+=[('',''),('Groups',', '.join(f'{name} {many}' for name,many in found.members().items()))]
    if found.groups:rows.append(('New groups',', '.join(found.groups)))
    columns(rows)
    special=found.with_rights()
    if special:
        blank_line();print('  Please check these, they get more rights:');blank_line()
        width=max(display_width(person['name']) for person in special)
        columns([(('Owner  ' if 'owner' in person['roles'] else 'IT     ')+person['name']+' '*(width-display_width(person['name'])),_rights_of(person)) for person in special],indent='    ')

def import_file(name):
    """Many people at once from a table. Nothing changes before the answer, and nothing at all when one line is wrong."""
    if not name:
        print('  Save the list in Excel as CSV UTF-8, copy it to this server and import it:');blank_line()
        print('    mlsk people import people.csv');blank_line()
        print('  The file looks like this. Only name and email are needed:');blank_line()
        for line in ('name,email,roles,groups','Ana Example,ana@example.com,owner,Accounting','Bor Example,bor@example.com,user,"Sales, Accounting"'):print('    '+line)
        return
    data=_load()
    try:found=people_import.read(data,os.path.expanduser(name))
    except FileNotFoundError:base.abort(f'There is no file {name}. Look at the files here with:','ls')
    except OSError as error:base.abort(f'{name} cannot be read: {error.strerror or error}')
    _heading('IMPORT')
    if found.wrong:
        _wrong(found.wrong);raise SystemExit(1)
    _preview(found)
    if not found.new:
        blank_line();print('  Everybody in the file is on the list already. Nothing was changed.');return
    n=len(found.new)
    try:
        while (answer:=_menu('Add 1 person' if n==1 else f'Add {n} people','Show everybody','Cancel'))==1:
            blank_line();_list(found.new)
            if found.known:
                blank_line();print('  Already there, not changed:');blank_line()
                columns([(person['name'],person['email']) for person in found.known])
    except EOFError:answer=2
    blank_line()
    if answer==2:
        print('  Nothing was changed.');return
    if not _save(found.data,'1 person is added to the list' if n==1 else f'{n} people are added to the list'):raise SystemExit(1)
    blank_line();print('  Create their accounts:');blank_line();_commands('mlsk people apply')

def _setup(q):
    q.add_argument('action',nargs='?',choices=['edit','import','apply','confirm','remove','delete','history']);q.add_argument('name',nargs='*')
    q.add_argument('--all',action='store_true');q.add_argument('--json',action='store_true')

@registry.command('people',also=('users','user','accounts','account','person','import'),setup=_setup,rows=[('ACCOUNTS AND SERVICES',370,'mlsk people','The list of people for mail and accounts: add, change, remove'),
                                              ('ACCOUNTS AND SERVICES',371,'mlsk people edit','The whole list in a text editor, for many people at once'),
                                              ('ACCOUNTS AND SERVICES',372,'mlsk people import FILE','Adds many people at once from a CSV file, for example from Excel'),
                                              ('ACCOUNTS AND SERVICES',373,'mlsk people apply','Creates and changes the accounts of the people on the list'),
                                              ('ACCOUNTS AND SERVICES',374,'mlsk people confirm','Gives the shared passwords to those who accepted the invitation'),
                                              ('ACCOUNTS AND SERVICES',375,'mlsk people remove NAME','Takes the access away, the files stay'),
                                              ('ACCOUNTS AND SERVICES',376,'mlsk people delete NAME','Gives the files of somebody who left to another person, or deletes them'),
                                              ('ACCOUNTS AND SERVICES',378,'mlsk people history [NAME] [--all]','What happened with the people and their accounts, and who did it')])
def _run_people(a):
    if a.action=='history':
        import cli.history as history
        return history.show_people(' '.join(a.name).strip(),a.all,a.json)
    if a.all or a.json:base.abort('This is only for the history:','mlsk people history --all')
    if not sys.stdin.isatty():base.abort('Run this in an interactive terminal:','mlsk people')
    if a.action in (None,'edit'):return edit() if a.action else show()
    if a.action=='import':return import_file(' '.join(a.name).strip())
    import cli.accounts as accounts
    accounts.run(a.action,' '.join(a.name).strip() or None)
