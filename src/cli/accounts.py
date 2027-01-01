"""mlsk people apply, confirm, remove and delete: the accounts of the people on the list (src/accounts.py, src/vault_people.py)."""
import os, platform
from collections import Counter
from terminal_format import blank_line, columns, command_block as _commands, display_width, status as _status, web_address
from terminal_format import output as print
import access
import accounts
import accounts_work
import app_registry
import catalogue
import choose_person
import history
import interaction
import mail_relay
import notifications
import people
import plugins
import setup_config
import vault_people
import vault_sync
import cli.base as base
import cli.password as passwords
import cli.services as services
import cli.vault as vault_commands

VAULT=accounts.VAULT
_label=accounts_work.label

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

def _organization(vault):
    """The organization for the shared passwords. Only an owner can make one, in the browser."""
    asked=False
    while True:
        found=vault.organizations()
        if len(found)==1:return vault.use(found[0])
        if found:
            print('  Which organization is for the people on the list?')
            return vault.use(found[_choose(*(item['name'] for item in found))-1])
        if asked:
            _status('',f'There is no organization in the account {vault.email} yet','error');blank_line()
        print('  Vaultwarden needs an organization for the shared passwords.')
        print('  Open Vaultwarden. On the left, under My vault, choose New organization and name it as your company.')
        web_address(vault.server)
        print('  To see your own logins again, switch from Admin Console to Password Manager.');blank_line()
        print('  [1] Done, check it');print('  [2] Cancel');blank_line()
        answer=interaction.choice(('1','2'));blank_line()
        if answer=='2':raise SystemExit(1)
        asked=True

def _opened():
    return vault_sync.opened('melSanKel needs the main Vaultwarden account for this, the one from the installation.')

def _note(event,person,services_=None,**values):accounts_work.note(base.ROOT,event,person,services_,**values)

def _names(services_):return ', '.join(_label(service) for service in services_)

def _by_id(data):return {person['id']:person for person in data['people']}

def _prepare(modules):
    """The groups and their rights."""
    for module in modules:
        with base.no_line(f'Preparing the groups of {module.LABEL}'):module.Accounts().prepare()

MANY=10  # with more people than this the plan is shown as numbers
LONG=3   # from so many people on it says how long it takes: about a minute for each on a small server

def _show_plan(plan,listed,state,short):
    """What `mlsk people apply` will do. Who loses access is always there by name."""
    def rows(part):
        if not short or len(part)<=MANY:return [(listed[key]['name'],_names(value)) for key,value in part.items()]
        count=Counter(service for value in part.values() for service in value)
        return [(_label(service),f'{many} '+('person' if many==1 else 'people')) for service,many in count.items()]
    sections=[]
    if plan.missing:sections.append(('These accounts are missing:',rows(plan.missing)))
    if plan.changes:sections.append(('These accounts change:',rows(plan.changes)))
    if plan.leaving:sections.append(('These people are not on the list any more and lose access:',[(state[key]['name'],_names(state[key]['services'])) for key in plan.leaving]))
    for number,(title,lines) in enumerate(sections):
        if number:blank_line()
        print('  '+title);blank_line();columns(lines)

def apply():
    data,state=people.load(base.ROOT),accounts.load(base.ROOT)
    if not data['people'] and not state:base.abort('Nobody is on the list yet. Add the people first:','mlsk people')
    if accounts.known_again(data,state):people.save(base.ROOT,data)
    modules=_modules()
    with base.no_line('Looking at the accounts'):
        existing={module.ID:module.Accounts().existing() for module in modules}
    data=accounts.keyed(data)  # from here on with the names that the groups have inside the services
    plan=accounts.Plan(data,state,modules,existing)
    if not plan:
        _prepare(modules)  # what was interrupted the last time
        _status('','Everybody on the list has their accounts','success');return
    if not _new_owners(plan):
        print('  Nothing was changed.');return
    listed=_by_id(data);many=max(len(plan.missing),len(plan.changes))>MANY
    _show_plan(plan,listed,state,many)
    do='Create them' if not plan.changes and not plan.leaving else 'Do it'
    while many and (answer:=_choose(do,'Show everybody','Cancel'))==2:_show_plan(plan,listed,state,False)
    if many and answer==3 or not many and _choose(do,'Cancel')==2:
        print('  Nothing was changed.');return
    with _opened() as (env,server):
        vault=vault_people.Vault(env,server);_organization(vault);_prepare(modules)
        with base.no_line('Moving the logins of the server'):moved=vault.keep_server_logins()
        if moved:_status('','The logins of the server are in the collection Server, only owners see it','success')
        for key in plan.leaving:_not_own(vault,state[key])
        work=_work(vault,modules,data,state)
        total=len({*plan.missing,*plan.changes})
        if total>=LONG:print(f'  This can take up to {total} minutes. Every person gets a line here when it is done.');blank_line()
        problems,known=_show(work.apply(plan,existing),total);_change_logins(env,known)
    if work.invited:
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

def _show_closed(event):
    """Says how it went. True when the person still has access somewhere."""
    person,failed,known=event['person'],event['failed'],event['passwords']
    for service,reason in failed:_status('',f'{person["name"]}, {_label(service)}: {reason}','error')
    if failed:
        _status('',f'{person["name"]} still has access there. Try it again with: mlsk people apply','warning');return True
    _status('',f'{person["name"]} has no access any more','success')
    for text in event['notes']:print('  '+text)
    if known:_passwords(f'{person["name"]} may still remember these shared passwords.',known)
    _logins(person,event['logins'])
    return False

def _passwords(text,names):
    blank_line();_status('',text,'warning')
    print('    Change them on the websites where they are used, then in Vaultwarden:');blank_line()
    for name in names:print('      '+name)
    blank_line()

def _logins(person,names):
    if not names:return
    blank_line();_status('',f"{person['name']} may still remember the passwords of these services of the server:",'warning');blank_line()
    for name in names:print('      '+name)
    blank_line()

def _show_lost(event):
    """Somebody who stays, but does not see some shared passwords any more."""
    name,groups=event['person']['name'],event['groups']
    what=[*(['an owner'] if event['owner'] else []),*(['part of IT'] if event['it'] else []),*(['in '+' and '.join(groups)] if groups else [])]
    one=len(groups)==1 and len(what)==1
    text=''
    if what:text=f"{name} is not {' or '.join(what)} any more, but may still remember {'its' if one else 'these'} shared passwords."
    elif event['hidden']:text=f"{name} does not see the shared passwords of {' and '.join(event['hidden'])} any more, but may still remember them."
    if event['passwords']:_passwords(text,event['passwords'])
    _logins(event['person'],event['logins'])

def _own_apps(closed):
    """melSanKel does not know who has an account in an application of its own."""
    apps=[(app['name'],app['url']) for app in base.apps() if app_registry.is_user_app(app) and app.get('deployment')=='deployed' and app.get('url')]
    if not apps or not closed:return
    who=' or '.join(person['name'] for person in closed)
    blank_line();_status('',f'These applications have their own accounts. If {who} has one there, remove it:','warning');blank_line()
    columns(apps,indent='    ')

def _tell_owners(listed):
    """On the phone too, so a new owner that nobody expected is noticed. Without a channel that answers, the work is still done."""
    for person in listed:
        try:notifications.notify('warning','New owner on '+platform.node(),f"{person['name']}, {person['email']}, added by {history.actor()['name']}.\nNot expected? Check it on the server: mlsk people",strict=False)
        except (OSError,RuntimeError,ValueError,KeyError):pass

def _show(events,total=1):
    """Every event of the work as a line. Returns for how many people something is left to do, and the logins of the server that somebody may remember."""
    wrong,closed,known,done=set(),[],set(),0
    for event in events:
        known.update(event.get('logins',[]))
        if event['event']=='ready':
            done+=1;_status('',f'The accounts of {event["person"]["name"]} are ready'+(f' ({done} of {total})' if total>1 else ''),'success')
        elif event['event']=='failed':
            wrong.add(event['person']['id']);_status('',f'{event["person"]["name"]}, {_label(event["service"])}: {event["reason"]}','error')
        elif event['event']=='owners':_tell_owners(event['people'])
        elif event['event']=='lost':_show_lost(event)
        elif _show_closed(event):wrong.add(event['person']['id'])
        else:closed.append(event['person'])
    _own_apps(closed);_ways_in(closed)
    return len(wrong),known

def _change_logins(env,names):
    """The passwords of the server that somebody may remember: melSanKel uses them too, so it changes them itself (B42)."""
    if not names:return
    found=[module for module in passwords.offered() if module.LABEL in names]
    others=sorted(names-{module.LABEL for module in found},key=str.casefold)
    if others:
        blank_line();print(f"  melSanKel does not change the passwords of these services: {', '.join(others)}")
    if not found:return
    blank_line();print('  New passwords for '+' and '.join(', '.join(module.LABEL for module in found).rsplit(', ',1))+'?')
    if _choose('Change them now (recommended)','I will do it myself')==2:
        print('  Do it soon, and only with these commands, because melSanKel uses the passwords too:');blank_line()
        _commands(*(f'mlsk password change {module.ID}' for module in found));return
    if passwords.change(found):
        try:vault_sync.save_changed(base.ROOT,base.apps(),catalogue.read_env,env)
        except accounts_work.PROBLEMS as error:
            _status('','The new passwords are not in Vaultwarden yet: '+accounts_work.reason(error),'error')
            print('  Save them with:');blank_line();_commands('mlsk vault sync');return
        _status('','The new passwords are in Vaultwarden. Whoever may see them has them there now','success')

def _ways_in(closed):
    """With a device of their own somebody still reaches the pages of the server, for example in Tailscale."""
    if not closed:return
    who=' or '.join(person['name'] for person in closed)
    for way in access.chosen(setup_config.load()):
        if hasattr(way,'LEAVES'):
            text,address=way.LEAVES
            blank_line();print('  '+text.format(who=who));web_address(address)

def _work(vault,modules,data,state):
    return accounts_work.Work(base.ROOT,vault,modules,data,state,{app['slug']:app['url'] for app in base.apps()},vault_commands.admin_page,base.no_line)

def _new_owners(plan):
    """An owner sees everything, so this is asked before anything else. True when it is right."""
    if not plan.new_owners:return True
    for person in plan.new_owners:_status('',f"New owner: {person['name']}, {person['email']}",'warning')
    one=len(plan.new_owners)==1
    print('    An owner sees every shared document and password, and all logins of this server.')
    if plan.owners:print('    Owners now: '+', '.join(person['name'] for person in plan.owners))
    return _choose('Yes, make this person an owner' if one else f'Yes, make these {len(plan.new_owners)} people owners','Cancel')==1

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
    picked=choose_person.choose(entries,question);blank_line()
    return picked

def rename_group(key,name):
    """The name in Vaultwarden, where only a person can change it. The other services follow when the list is saved."""
    if not any(VAULT in entry.get('services',{}) for entry in accounts.load(base.ROOT).values()):return
    if os.geteuid()==0:base.abort('Run this without sudo:','mlsk people')
    if not services.is_running(VAULT):base.abort('Vaultwarden is not running. Start it first:',f'mlsk start {VAULT}')
    with _opened() as (env,server):
        vault=vault_people.Vault(env,server);_organization(vault)
        with base.no_line('Changing Vaultwarden'):vault.rename_group(key,name)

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
        failed,known=_show(_work(vault,modules,accounts.keyed(left),state).close([person]));_change_logins(env,known)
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
                found=page.account(*accounts_work.vault_account(person))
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
