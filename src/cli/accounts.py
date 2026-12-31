"""mlsk people apply, confirm, remove and delete: the accounts of the people on the list (src/accounts.py, src/vault_people.py)."""
import os, subprocess
from terminal_format import blank_line, columns, display_width, status as _status, web_address
from terminal_format import output as print
import accounts
import history
import interaction
import mail_relay
import people
import plugins
import vault_people
import vault_sync
import cli.base as base
import cli.services as services
import cli.vault as vault_commands

VAULT=accounts.VAULT
PROBLEMS=(OSError,RuntimeError,ValueError,KeyError,subprocess.SubprocessError)

def _label(service):return plugins.get('services',service).LABEL

def _first(name):return name.split()[0]

def _choose(*labels):
    blank_line()
    for number,label in enumerate(labels,1):print(f'  [{number}] {label}')
    blank_line()
    answer=int(interaction.choice(tuple(str(n) for n in range(1,len(labels)+1))))
    blank_line()
    return answer

def _modules():
    """The running services with accounts. A stopped one stops the whole work, so nobody is left with half of the accounts."""
    found=accounts.with_accounts({app['slug'] for app in base.apps()})
    for service in [*(module.ID for module in found),VAULT]:
        if not services.is_running(service):base.abort(f'{_label(service)} is not running. Start it first:',f'mlsk start {service}')
    return found

def _reason(error):
    text=str(error).strip().splitlines()
    return text[0] if text else type(error).__name__

def _organization(vault):
    """The organization for the shared passwords. Only an owner can make one, in the browser."""
    while True:
        found=vault.organizations()
        if len(found)==1:return vault.use(found[0])
        if found:
            print('  Which organization is for the people on the list?')
            return vault.use(found[_choose(*(item['name'] for item in found))-1])
        print('  Vaultwarden needs an organization for the shared passwords.')
        print('  Open Vaultwarden. On the left, under My vault, choose New organization and name it as your company.')
        web_address(vault.server)
        print('  To see your own logins again, switch from Admin Console to Password Manager.');blank_line()
        print('  [1] Done, check it');print('  [2] Cancel');blank_line()
        answer=interaction.choice(('1','2'));blank_line()
        if answer=='2':raise SystemExit(1)

def _opened():
    return vault_sync.opened('melSanKel needs the main Vaultwarden account for this, the one from the installation.')

def _note(event,person,services_=None,**values):
    """In the history of people. An empty list of services says nothing."""
    if services_!=[]:history.add(event,root=base.ROOT,id=person['id'],name=person['name'],**({} if services_ is None else {'services':[_label(service) for service in services_]}),**values)

def _names(services_):return ', '.join(_label(service) for service in services_)

def _by_id(data):return {person['id']:person for person in data['people']}

def _prepare(modules):
    """The groups and their rights."""
    for module in modules:
        with base.no_line(f'Preparing the groups of {module.LABEL}'):module.Accounts().prepare()

def apply():
    data,state=people.load(base.ROOT),accounts.load(base.ROOT)
    if not data['people'] and not state:base.abort('Nobody is on the list yet. Add the people first:','mlsk people')
    if accounts.known_again(data,state):people.save(base.ROOT,data)
    modules=_modules()
    with base.no_line('Looking at the accounts'):
        existing={module.ID:module.Accounts().existing() for module in modules}
    plan=accounts.Plan(data,state,modules,existing)
    if not plan:
        _prepare(modules)  # what was interrupted the last time
        _status('','Everybody on the list has their accounts','success');return
    listed=_by_id(data);sections=[]
    if plan.missing:sections.append(('These accounts are missing:',[(listed[key]['name'],_names(value)) for key,value in plan.missing.items()]))
    if plan.changes:sections.append(('These accounts change:',[(listed[key]['name'],_names(value)) for key,value in plan.changes.items()]))
    if plan.leaving:sections.append(('These people are not on the list any more and lose access:',[(state[key]['name'],_names(state[key]['services'])) for key in plan.leaving]))
    for number,(title,rows) in enumerate(sections):
        if number:blank_line()
        print('  '+title);blank_line();columns(rows)
    if _choose('Create them' if not plan.changes and not plan.leaving else 'Do it','Cancel')==2:
        print('  Nothing was changed.');return
    problems=0;invited=[]
    with _opened() as (env,server):
        vault=vault_people.Vault(env,server);_organization(vault);_prepare(modules)
        with base.no_line('Moving the logins of the server'):moved=vault.keep_server_logins()
        if moved:_status('','The logins of the server are in the collection Server, only owners see it','success')
        locked=[key for key in plan.missing if state.get(key,{}).get('services',{}).get(VAULT,{}).get('locked')]
        if locked:  # somebody comes back
            with base.no_line('Opening the vault again'),vault_commands.admin_page(server) as page:
                for key in locked:
                    found=page.account(*_vault_account(state[key]))
                    if found:page.unlock(found)
                    del state[key]['services'][VAULT]['locked']
            accounts.save(base.ROOT,state)
        for key in dict.fromkeys([*plan.missing,*plan.changes]):
            person=listed[key];failed=_one(vault,modules,data,state,person,[*plan.missing.get(key,[]),*plan.changes.get(key,[])],existing,invited)
            wrong=[service for service,_ in failed]
            for event,done in (('account.made',plan.missing),('account.changed',plan.changes)):_note(event,person,[service for service in done.get(key,[]) if service not in wrong])
            _note('account.failed',person,wrong,ok=False)
            if failed:
                problems+=1
                for service,reason in failed:_status('',f'{person["name"]}, {_label(service)}: {reason}','error')
            else:_status('',f'The accounts of {person["name"]} are ready','success')
        for key in plan.leaving:_not_own(vault,state[key])
        if plan.leaving:problems+=_close(vault,modules,state,[{'id':key,**state[key]} for key in plan.leaving])
    if invited:
        blank_line()
        if mail_relay.saved(base.ROOT).get('sender'):
            print('  Everybody gets an email from Vaultwarden and chooses a master password there.')
        else:
            print('  Mail is off, so the invitations from Vaultwarden wait in Mailpit. Open them there and give each person the link:')
            web_address(base.app('mailpit')['url'])
        print('  Then confirm them with: mlsk people confirm')
    if problems:
        blank_line();print('  The rest is done. Try it again with: mlsk people apply')
        raise SystemExit(1)

def _one(vault,modules,data,state,person,wanted,existing,invited):
    """Everything for one person. What fails is said and does not stop the rest. Returns [(service, reason)]."""
    failed=[];addresses={app['slug']:app['url'] for app in base.apps()}
    made=state.get(person['id'],{}).get('services',{})
    for module in modules:
        if module.ID not in wanted:continue
        try:
            with base.no_line(f'{person["name"]}: {module.LABEL}'):
                there=made.get(module.ID,{}).get('user')
                if there and existing[module.ID].get(there,{}).get('active'):
                    module.Accounts().change(there,accounts.spec(person),accounts.groups_before(state,person,module.ID));user=there
                else:
                    user=accounts.make(module,person,existing,lambda service,name:vault.password_for(person,service.LABEL,addresses[service.ID],name,accounts.new_password()),
                                       accounts.groups_before(state,person,module.ID),accounts.used_names(state,module.ID),known=there)
            accounts.record(state,person,module.ID,user=user,spec=accounts.spec(person));accounts.save(base.ROOT,state)
        except PROBLEMS as error:failed.append((module.ID,_reason(error)))
    if VAULT in wanted:
        try:
            spec=accounts.vault_spec(data,person)
            with base.no_line(f'{person["name"]}: Vaultwarden'):result,member=vault.give(person,spec,accounts.membership(state.get(person['id'],{})))
            accounts.record(state,person,VAULT,user=person['email'],member=member,spec=spec);accounts.save(base.ROOT,state)
            if result=='invited':invited.append(person)
        except PROBLEMS as error:failed.append((VAULT,_reason(error)))
    return failed

def _vault_account(entry):
    """How the account of a person in Vaultwarden is found. The id first: the person can change the address."""
    made=entry.get('services',{}).get(VAULT,{})
    return [name for name in (made.get('account'),made.get('user'),entry.get('email')) if name]

def _close(vault,modules,state,leaving):
    """No access from here on, also not to the own vault. The files, the documents and the vault stay. Returns for how many it did not work.
    The accounts in Vaultwarden come last and together: for them it starts twice."""
    done=[(person,*_close_one(vault,modules,state,person)) for person in leaving]
    vaults=[(person,failed) for person,failed,_ in done if VAULT in state[person['id']]['services'] and not any(service==VAULT for service,_ in failed)]
    if vaults:
        try:
            with base.no_line('Locking the personal vault'),vault_commands.admin_page(vault.server) as page:
                for person,failed in vaults:
                    found=page.account(*_vault_account(state[person['id']]))
                    if found and found['email'].casefold()==vault.email.casefold():failed.append((VAULT,'This is the account you are signed in with'));continue
                    if found:page.lock(found)
                    state[person['id']]['services'][VAULT]['locked']=True
        except PROBLEMS as error:
            for person,failed in vaults:
                if not state[person['id']]['services'][VAULT].get('locked'):failed.append((VAULT,_reason(error)))
        accounts.save(base.ROOT,state)
    return sum(_closed(state,person,failed,known) for person,failed,known in done)

def _close_one(vault,modules,state,person):
    """Returns ([(service, reason)] that did not work, the shared passwords that the person knew)."""
    failed=[];made=state[person['id']]['services']
    for module in modules:
        user=made.get(module.ID,{}).get('user')
        if not user:continue
        try:
            with base.no_line(f'Closing {module.LABEL}'):
                if module.Accounts().existing().get(user,{}).get('active'):module.Accounts().close(user)
        except PROBLEMS as error:failed.append((module.ID,_reason(error)))
    known=[]
    try:
        with base.no_line('Closing the shared passwords'):
            member=vault.member(*accounts.membership(state[person['id']])) if VAULT in made else None
            if member:
                if member['status']==vault_people.CONFIRMED:known=vault.known_passwords(person,member)
                if member.get('userId'):made[VAULT]['account']=member['userId'];accounts.save(base.ROOT,state)
                vault.remove(member)
    except PROBLEMS as error:failed.append((VAULT,_reason(error)))
    return failed,known

def _closed(state,person,failed,known):
    """Says how it went. True when the person still has access somewhere."""
    for service,reason in failed:_status('',f'{person["name"]}, {_label(service)}: {reason}','error')
    if failed:
        _note('account.not_closed',person,[service for service,_ in failed],ok=False)
        _status('',f'{person["name"]} still has access there. Try it again with: mlsk people apply','warning');return True
    state[person['id']]['closed']=accounts.now();accounts.save(base.ROOT,state)
    _note('account.closed',person,list(state[person['id']]['services']))
    _status('',f'{person["name"]} has no access any more','success')
    if known:
        blank_line();print(f'  {_first(person["name"])} knew these shared passwords, change them:');blank_line()
        for name in known:print('    '+name)
    return False

def _not_own(vault,person):
    member=vault.member(*accounts.membership(person))
    if member and vault.email.casefold()==member['email'].casefold():base.abort(f"You are signed in as {person['name']}. Another owner has to do this.")

def _find(entries,name,question):
    """The person of that name or address; without a name there is a menu."""
    if name:
        found=[entry for entry in entries if name.casefold() in (entry['name'].casefold(),entry['email'].casefold())]
        if len(found)==1:return found[0]
        if len(found)>1:base.abort(f'There is more than one {name}. Use the email address.')
        base.abort(f'{name} is not there. The names are: '+', '.join(entry['name'] for entry in entries) if entries else 'There is nobody.')
    if not entries:
        print('  There is nobody.');return None
    print('  '+question)
    picked=_choose(*(f"{entry['name']}, {entry['email']}" for entry in entries),'Go back')
    return entries[picked-1] if picked<=len(entries) else None

def has_accounts(person):
    entry=accounts.load(base.ROOT).get(person['id'])
    return bool(entry and entry.get('services') and not entry.get('closed'))

def remove(name=None):
    data,state=people.load(base.ROOT),accounts.load(base.ROOT);listed=_by_id(data)
    entries=[*data['people'],*({'id':key,**entry} for key,entry in state.items() if key not in listed and not entry.get('closed'))]
    person=_find(entries,name,'Who leaves?')
    if not person:return
    left={**data,'people':[entry for entry in data['people'] if entry['id']!=person['id']]}
    try:left=people.checked(left)
    except people.Problems as problems:base.abort(problems.found[0]+'. Make somebody else the owner first:' if problems.found[0]=='The list needs an owner' else problems.found[0],'mlsk people')
    if not has_accounts(person):
        people.save(base.ROOT,left);_status('',person['name']+' is no longer on the list','success');return
    modules=_modules();made=state[person['id']]['services']
    places=[module.LABEL for module in modules if module.ID in made]+(['Vaultwarden'] if VAULT in made else [])
    print(f"  {person['name']} loses access to {', '.join(places[:-1])+' and '+places[-1] if len(places)>1 else places[0]}{', also to the personal vault' if VAULT in made else ''}.")
    print('  Nothing is deleted yet. To delete everything later: mlsk people delete')
    if _choose('Remove access','Cancel')==2:
        print('  Nothing was changed.');return
    with _opened() as (env,server):
        vault=vault_people.Vault(env,server);_organization(vault);_not_own(vault,state[person['id']])
        # Off the list first: when something fails now, `mlsk people apply` still knows that the person has to go.
        people.save(base.ROOT,left)
        failed=_close(vault,modules,state,[person])
    if failed:raise SystemExit(1)

def delete(name=None):
    data,state=people.load(base.ROOT),accounts.load(base.ROOT)
    closed=[{'id':key,**entry} for key,entry in state.items() if entry.get('closed') and not entry.get('deleted')]
    if name and not any(name.casefold() in (entry['name'].casefold(),entry['email'].casefold()) for entry in closed) and \
            any(name.casefold() in (person['name'].casefold(),person['email'].casefold()) for person in data['people']):
        base.abort(f'{name} still has access. Remove it first:',f'mlsk people remove "{name}"')
    person=_find(closed,name,'Whose data?')
    if not person:return
    modules=[module for module in _modules() if module.ID in person['services']]
    if VAULT in person['services']:
        print(f"  The personal vault of {person['name']} is deleted too. Nobody can open it, and it cannot be brought back.");blank_line()
    print(f"  What happens to the files and documents of {person['name']}?")
    answer=_choose('Give them to another person','Delete them','Cancel')
    if answer==3:
        print('  Nothing was changed.');return
    to=None
    if answer==1:
        able=[entry for entry in data['people'] if all(module.ID in state.get(entry['id'],{}).get('services',{}) for module in modules)]
        if not able:base.abort('Nobody else has these accounts yet. Create them first:','mlsk people apply')
        to=_find(able,None,'Who gets them?')
        if not to:return
    else:
        word=interaction.ask(f"type {_first(person['name'])} to delete them (Enter cancels)",optional=True);blank_line()
        if (word or '').strip().casefold()!=_first(person['name']).casefold():
            print('  Nothing was changed.');return
    for module in modules:
        with base.no_line(f'{module.LABEL}'):
            found=module.Accounts().existing();user=person['services'][module.ID]['user']
            if user in found:module.Accounts().delete(user,state[to['id']]['services'][module.ID]['user'] if to else None)
        accounts.forget(state,person['id'],module.ID);accounts.save(base.ROOT,state)
    with _opened() as (env,server):
        vault=vault_people.Vault(env,server);_organization(vault)
        with base.no_line('Vaultwarden'):vault.forget(person)
        if VAULT in person['services']:
            with base.no_line('Deleting the personal vault'),vault_commands.admin_page(server) as page:
                found=page.account(*_vault_account(person))
                if found and found['email'].casefold()==vault.email.casefold():base.abort('This is the account you are signed in with. It was not deleted.')
                if found:page.delete(found)
    if VAULT in state[person['id']]['services']:accounts.forget(state,person['id'],VAULT)
    state[person['id']]['deleted']=accounts.now();accounts.save(base.ROOT,state)
    if to:_note('files.given',person,to=to['name'],to_id=to['id'])
    else:_note('files.deleted',person)
    _status('',f"{to['name']} has the files and documents of {person['name']}" if to else f"The files and documents of {person['name']} are deleted",'success')
    if mail_relay.through_cloudflare(base.ROOT):
        blank_line();print(f"  Cloudflare still has the address of {_first(person['name'])}. Delete it there:");print('  Email Routing > Destination addresses')

def _numbered(listed,*others):
    """People to choose from, one on a line. Returns the numbers that belong to them and those of the other choices."""
    width=max(display_width(person['name']) for person in listed)
    rows=[person['name']+' '*(width-display_width(person['name'])+2)+person['email'] for person in listed]+list(others)
    for number,row in enumerate(rows,1):print(f'  [{number}] {row}')
    blank_line()
    numbers=[str(number) for number in range(1,len(rows)+1)]
    return numbers[:len(listed)],numbers[len(listed):]

def _chosen(listed,question):
    """Some of these people, all or nobody."""
    more=len(listed)>1
    mine,others=_numbered(listed,*(['All of them'] if more else []),'Not now')
    print('  '+question+(' You can enter more numbers, for example 1 2.' if more else ''));blank_line()
    picked=interaction.choices([*mine,*others],alone=tuple(others))
    blank_line()
    if others[-1] in picked:return []
    return listed if more and others[0] in picked else [listed[int(number)-1] for number in picked]

def _people(n):return '1 person' if n==1 else f'{n} people'

def _ask(accepted,silent):
    """What to do about the invitations: (who is confirmed, who gets another one)."""
    confirmed,again=[],[]
    if accepted:
        print(f'  Accepted, {_people(len(accepted))}. Confirm them, so they get the shared passwords:');blank_line()
        confirmed=_chosen(accepted,'Who gets the shared passwords?')
    if silent:
        print(f'  Not accepted yet, {_people(len(silent))}:');blank_line()
        columns([(person['name'],person['email']) for person in silent])
        blank_line();print('  An invitation is valid for five days.')
        if len(silent)==1:again=silent if _choose('Send it again','Not now')==1 else []
        else:
            answer=_choose('Send the invitations again','Choose who gets it again','Not now')
            again=silent if answer==1 else _chosen(silent,'Who gets the invitation again?') if answer==2 else []
    return confirmed,again

def _by_status(data,status):
    """(accepted, not accepted yet), by name. `status`: what Vaultwarden says about a person."""
    listed=sorted(data['people'],key=lambda person:person['name'].casefold())
    return tuple([person for person in listed if status(person)==wanted] for wanted in (vault_people.ACCEPTED,vault_people.INVITED))

def confirm():
    """The database says without a password who accepted, so the master password is asked only when there is something to do."""
    data,state=people.load(base.ROOT),accounts.load(base.ROOT);_modules()
    def member_of(person):return state.get(person['id'],{}).get('services',{}).get(VAULT,{}).get('member')
    def member(vault,person):return vault.member(*accounts.membership(state.get(person['id'],{})),person['email'])
    def asked(accepted,silent):
        if not accepted and not silent:_status('','Everybody is confirmed','success')
        return _ask(accepted,silent)
    def carry_out(vault,confirmed,again):
        if confirmed:
            with base.no_line('Confirming'):
                for person in confirmed:vault.confirm(member(vault,person));_note('account.confirmed',person)
            _status('',f"{', '.join(person['name'] for person in confirmed)}: the shared passwords are open to them" if len(confirmed)>1 else f"{confirmed[0]['name']} has the shared passwords",'success')
        if again:
            with base.no_line('Sending'):
                for person in again:vault.invite_again(member(vault,person));_note('account.invited',person)
            _status('','The invitations are sent again' if len(again)>1 else 'The invitation is sent again','success')
    known=plugins.get('services',VAULT).invitations(base.ROOT)
    if known is not None and all(member_of(person) in known for person in data['people'] if state.get(person['id'],{}).get('services',{}).get(VAULT)):
        confirmed,again=asked(*_by_status(data,lambda person:known.get(member_of(person))))
        if not confirmed and not again:return
        with _opened() as (env,server):
            vault=vault_people.Vault(env,server);_organization(vault);carry_out(vault,confirmed,again)
        return
    with _opened() as (env,server):
        vault=vault_people.Vault(env,server);_organization(vault)
        with base.no_line('Looking at the invitations'):found={person['id']:(member(vault,person) or {}).get('status') for person in data['people']}
        carry_out(vault,*asked(*_by_status(data,lambda person:found[person['id']])))

ACTIONS={'apply':lambda name:apply(),'confirm':lambda name:confirm(),'remove':remove,'delete':delete}

def run(action,name):
    if os.geteuid()==0:base.abort('Run this without sudo:',f'mlsk people {action}')
    try:ACTIONS[action](name)
    except people.Problems as problems:base.abort(problems.found[0]+'. Correct the list:','mlsk people edit')
    except vault_people.VaultError as error:base.abort(str(error))
    except EOFError:blank_line();print('  Stopped. What was done stays. Go on with: mlsk people apply')
    except RuntimeError as error:base.abort(str(error))
