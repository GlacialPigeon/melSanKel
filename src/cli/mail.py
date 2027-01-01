"""mlsk mail: where the mail of the services goes (src/mail_relay.py), and mail from printers, cameras and other devices to Mailpit."""
import contextlib, smtplib, subprocess, sys, time
from terminal_format import Progress, blank_line, columns, display_width, heading as _heading, status as _status
from terminal_format import output as print, command_block as _commands, web_address
from catalogue import read_env
import backup_manager
import catalogue
import history
import interaction
import mail_relay
import people
import plugins
import cli.registry as registry
import cli.base as base

ON,OFF='sudo mlsk mail on','sudo mlsk mail off'
DEVICES_ON,DEVICES_OFF='sudo mlsk mail devices on','sudo mlsk mail devices off'
GMAIL,APP_PASSWORDS='smtp.gmail.com','https://myaccount.google.com/apppasswords'
ONLY_HERE='127.0.0.1::1025'  # any free port, see services/mailpit.py

# --- devices in the network that send to Mailpit

def _listens():
    return read_env(base.ROOT/'mailpit/.env').get('SMTP_PUBLISH')

def _start(slug):
    base.compose(slug,'up','-d','--wait','--wait-timeout','180','--pull','never')

def _listen(address):
    """Publish the port for mail on this address. When it cannot be (another program has it), everything is as it was."""
    before=_listens()
    if before is None:base.abort('This installation was made before Mailpit could take mail from devices.')
    with base.no_line('Starting Mailpit'),backup_manager.operation_lock():
        base.env_update('mailpit',{'SMTP_PUBLISH':address})
        try:_start('mailpit')
        except RuntimeError:
            base.env_update('mailpit',{'SMTP_PUBLISH':before});_start('mailpit')
            raise

def _devices(value):
    is_on=_listens() not in (None,ONLY_HERE)
    if value is None:
        _status('','Devices in your network '+('can' if is_on else 'cannot')+' send mail to this server. Turn it '+('off:' if is_on else 'on:'),'success' if is_on else 'info')
        blank_line();_commands(DEVICES_OFF if is_on else DEVICES_ON)
        return
    base.require_root()
    if value=='off':
        if not is_on:_status('','It was off already','info');return
        _listen(ONLY_HERE);history.add('mail.devices_off');_status('','Devices in your network can no longer send mail to this server','success')
        return
    _listen(base.HOST+':1025:1025')
    if not is_on:history.add('mail.devices_on')
    _status('','Devices in your network can send mail to this server','success')
    blank_line();columns([('Server',base.HOST),('Port','1025, without encryption and password')]);blank_line()
    print('  If the device wants a username and a password, write any. The username is shown beside its mail.')
    if mail_relay.saved(base.ROOT):print('  Mail to the people on your list leaves this server, the rest stays. Anyone in your network can send it.')
    else:print('  The mail never leaves this server. Anyone in your network can send it.')
    print('  Turn it off: '+DEVICES_OFF)

# --- mail that leaves the server

def _to_the_list(n):
    return 'Mail goes to the '+('1 person' if n==1 else f'{n} people')+' on your list'

def _people():
    try:listed=people.load(base.ROOT)['people']
    except people.Problems:base.abort('The list of people cannot be used like this. Correct it:','mlsk people edit')
    if not listed:base.abort('Nobody is on the list yet. Add people first:','mlsk people')
    return listed

def _apply(values,sender):
    """Mailpit and the services that send mail get the new settings; only those that changed start again. When Mailpit does not start with
    them, everything is as it was."""
    slugs={app['slug'] for app in base.apps()}
    changes={mail_relay.SERVICE:values,**{slug:{key:sender} for slug,key in mail_relay.senders(slugs).items()}}
    before={slug:{key:read_env(base.ROOT/slug/'.env').get(key,'') for key in new} for slug,new in changes.items()}
    changed=[slug for slug in changes if before[slug]!=changes[slug]]
    with base.no_line('Changing the mail settings'),backup_manager.operation_lock():
        try:
            for slug in changed:base.env_update(slug,changes[slug]);_start(slug)
        except RuntimeError:
            for slug in changed:base.env_update(slug,before[slug])
            for slug in changed:
                with contextlib.suppress(RuntimeError):_start(slug)  # the others go back too; the first reason is told
            raise

def _choose(*labels):
    blank_line()
    for number,label in enumerate(labels,1):print(f'  [{number}] {label}')
    blank_line()
    answer=int(interaction.choice(tuple(str(n) for n in range(1,len(labels)+1))))
    blank_line()
    return answer

def _recipients(listed):
    """Who gets the test message: one person, or everybody."""
    if len(listed)==1:return listed
    blank_line();print('  Who gets the test message?')
    number=_choose(*(f"{person['name']}, {person['email']}" for person in listed),'Everybody')
    return listed if number>len(listed) else [listed[number-1]]

NOT_CONFIRMED='has not confirmed the address yet, so no mail goes there'
TRY_ALL='sudo mlsk mail test'

def _told(chosen,refused):
    """One line for every person. `refused`: {address: why}."""
    if len(chosen)==1 and not refused:_status('',f"The test message was sent to {chosen[0]['email']}",'success');return
    width=max(display_width(person['name']) for person in chosen)
    for person in chosen:
        why=refused.get(person['email'])
        _status('',person['name']+' '*(width-display_width(person['name'])+2)+(why or 'sent'),'error' if why else 'success')

def _how_to_confirm(server):
    provider=plugins.get('providers',catalogue.PROVIDER)
    where=getattr(provider,'MAIL_CONFIRM','') if getattr(provider,'MAIL',{}).get('server')==server else ''
    return where or 'The address has to be confirmed at your mail provider first.'

def _not_yet(waiting,server):
    """Mail works, but not for these people yet."""
    names=[person['name'] for person in waiting]
    blank_line();print('  '+(names[0]+' gets' if len(names)==1 else ', '.join(names[:-1])+' and '+names[-1]+' get')+' no mail until the address is confirmed. '+_how_to_confirm(server))
    print('  Then check it with: '+TRY_ALL)

def _port(value):
    return None if value.isdigit() and 0<int(value)<65536 else 'enter a number, usually 587 or 465.'

def _server(value):
    return None if not any(sign in value for sign in ' /:@') else 'enter only the name, such as smtp.example.com.'

def _gmail(known):
    """Only the address and a password: the rest is always the same. Returns the password."""
    if known.get('server')!=GMAIL:known.update(server=GMAIL,port='587',username=None)
    known['username']=known['sender']=interaction.ask('Gmail address',default=known['username'],check=people.email_problem)
    blank_line()
    print('  Your usual password does not work here. Create an app password:')
    web_address(APP_PASSWORDS)
    print('  Google offers it only when 2-Step Verification is on.')
    blank_line()
    return ''.join(interaction.ask('App password',secret=True).split())  # Google shows it with spaces

def _provider(known):
    """Any other mailbox. Returns the password."""
    print('  Look in the help of your provider for "SMTP" or "outgoing mail".')
    blank_line()
    known['server']=interaction.ask('Server for outgoing mail'+('' if known.get('server') else ', for example smtp.example.com'),default=known.get('server'),check=_server,called='Server')
    known['port']=interaction.ask('Port, usually 587 or 465',default=known['port'],check=_port,called='Port')
    known['username']=interaction.ask('Username, often the whole email address',default=known.get('username'))
    password=interaction.ask('Password',secret=True,strip=False)
    # Most providers accept only the address of the mailbox itself, so that is offered first.
    if known['sender']==catalogue.EMAIL and not people.email_problem(known['username']):known['sender']=known['username']
    known['sender']=interaction.ask('Sender address, your provider must allow it',default=known['sender'],check=people.email_problem)
    return password

def _domain_provider(known):
    """The provider of the domain sends the mail too, so only its token is asked. Returns the token."""
    provider=plugins.get('providers',catalogue.PROVIDER)
    if known.get('server')!=provider.MAIL['server']:known['sender']='noreply@'+catalogue.DOMAIN
    known.update(provider.MAIL)
    for line in provider.mail_steps():
        if line.startswith('https://'):web_address(line)
        else:print(line)
    blank_line()
    token=''.join(interaction.ask(provider.TOKEN_LABEL,secret=True).split())
    known['sender']=interaction.ask('Sender address',default=known['sender'],check=lambda v:people.email_problem(v) or (None if v.casefold().endswith('@'+catalogue.DOMAIN) else f'enter an address that ends in @{catalogue.DOMAIN}.'))
    return token

def _where():
    """The question about the mailbox. Returns the function that asks for the rest."""
    provider=plugins.get('providers',catalogue.PROVIDER)
    choices=[(provider.LABEL,provider.MAIL_TEXT,_domain_provider)] if hasattr(provider,'MAIL') else []
    choices+=[('Gmail','Mail comes from your Gmail address.',_gmail),('Another provider' if choices else 'Another provider, also with your own domain','',_provider)]
    return choices[_choose(*(label+('\n      '+text if text else '') for label,text,_ in choices))-1][2]

def turn_on():
    listed=_people()
    known={'port':'587','sender':catalogue.EMAIL,**mail_relay.saved(base.ROOT)}
    _heading('MAIL')
    print('  Mail goes only to the people on your list. Everything else stays in Mailpit.')
    print('  A mail provider sends it for this server.')
    blank_line()
    print('  Which one do you want to use?')
    ask=_where()
    password=None
    while True:
        if password is None:password=ask(known)
        chosen,refused,kind=_recipients(listed),{},''
        blank_line()
        try:
            with Progress('Sending the test message') as progress:
                try:
                    for person in chosen:
                        try:kind=mail_relay.try_out(known['server'],int(known['port']),known['username'],password,known['sender'],person['email'])
                        except mail_relay.Unconfirmed as problem:
                            kind=kind or problem.kind;refused[person['email']]=NOT_CONFIRMED
                finally:progress.clear()
        except mail_relay.Refused as problem:
            _status('',str(problem),'error')
            password=None
            if _choose('Change the settings','Not now, save nothing')==1:continue
            return
        _told(chosen,refused)
        if len(refused)==len(chosen):  # the sign-in worked, so nothing has to be typed again
            blank_line();print('  The settings are right. '+_how_to_confirm(known['server']))
            answer=_choose('Turn it on','Try again','Not now, save nothing')
            if answer==2:continue
            if answer==3:return
            break
        blank_line();print('  Did it arrive? Look in the spam folder too.')
        answer=_choose('Yes, turn it on','No, change the settings','Not now, save nothing')
        if answer==2:password=None;continue
        if answer==3:return
        break
    _apply(mail_relay.settings(known['server'],int(known['port']),known['username'],password,kind,known['sender'],[person['email'] for person in listed]),known['sender'])
    history.add('mail.on')
    _status('',_to_the_list(len(listed)),'success')
    if refused:_not_yet([person for person in chosen if person['email'] in refused],known['server'])

def turn_off():
    if not mail_relay.saved(base.ROOT):_status('','It was off already','info');return
    _apply({**mail_relay.OFF,'MAIL_SENDER':''},catalogue.EMAIL)
    history.add('mail.off')
    _status('','All mail stays on this server, in Mailpit','success')

def refresh():
    """The list of people changed: Mailpit gets the new recipients. Nothing happens while mail is off."""
    key=mail_relay.PREFIX+'MATCHING'
    if not mail_relay.saved(base.ROOT):return
    wanted=mail_relay.recipients(mail_relay.addresses(base.ROOT))
    before=read_env(base.ROOT/'mailpit/.env').get(key,'')
    if before==wanted:return
    with base.no_line('Changing who gets mail'),backup_manager.operation_lock():
        base.env_update('mailpit',{key:wanted})
        try:_start('mailpit')
        except RuntimeError:
            base.env_update('mailpit',{key:before})  # the next change of the list tries again
            raise

def test():
    """Through Mailpit, the way of every service, so the whole path is tried."""
    if not mail_relay.saved(base.ROOT):base.abort('Mail does not leave this server yet. Turn it on:',ON)
    sender,chosen,refused=mail_relay.saved(base.ROOT)['sender'],_recipients(_people()),{}
    port=subprocess.run(['docker','port','mlsk-mailpit','1025/tcp'],capture_output=True,text=True).stdout.split()
    for person in chosen:
        started=time.time()
        try:
            host,_,number=port[0].rpartition(':')
            with smtplib.SMTP(host,int(number),timeout=mail_relay.TIMEOUT*2) as connection:connection.send_message(mail_relay.message(sender,person['email']))
        except (IndexError,ValueError,OSError,smtplib.SMTPException):base.abort('Mailpit does not take mail. Look at its log:','mlsk logs mailpit')
        # Only what was written since this message: the answer to the one before is not that of this person.
        log=subprocess.run(['docker','logs','--since',f'{started:.3f}','mlsk-mailpit'],capture_output=True,text=True)
        why=mail_relay.last_error(log.stdout+log.stderr)
        if why==mail_relay.UNCONFIRMED:refused[person['email']]=NOT_CONFIRMED
        elif why:base.abort(f'The mail server did not take the message, {why}. Change the settings:',ON)
    _told(chosen,refused)
    if refused:_not_yet([person for person in chosen if person['email'] in refused],mail_relay.saved(base.ROOT)['server'])

def show():
    known=mail_relay.saved(base.ROOT)
    if known:
        _status('',_to_the_list(len(mail_relay.addresses(base.ROOT)))+'. Everything else stays in Mailpit','success')
        blank_line();columns([('Server',known['server']+':'+known['port']),('Sender',known['sender'])])
    else:
        _status('','All mail stays on this server, in Mailpit. Send it to the people on your list:','info')
        blank_line();_commands(ON)
    blank_line();_devices(None)

def _setup(q):
    q.add_argument('action',nargs='?',choices=['on','off','test','devices'])
    q.add_argument('value',nargs='?',choices=['on','off'])

@registry.command('mail',also=('email','smtp','mailpit'),setup=_setup,docker=True,rows=[('MAIL',700,'mlsk mail','Shows where mail goes'),
                                                         ('MAIL',701,ON,'Sends mail to the people on your list'),
                                                         ('MAIL',702,OFF,'Keeps all mail on this server'),
                                                         ('MAIL',703,'sudo mlsk mail test','Sends a test message to one person or everybody'),
                                                         ('MAIL',704,DEVICES_ON,'A printer or a camera can send mail to this server'),
                                                         ('MAIL',705,DEVICES_OFF,'Turn that off')])
def _run(a):
    if a.value and a.action!='devices':base.abort('Write it like this:',f'sudo mlsk mail {a.action}')
    if a.action=='devices':return _devices(a.value)
    if a.action is None:return show()
    base.require_root()
    if a.action=='off':return turn_off()
    if not sys.stdin.isatty():base.abort('Run this in an interactive terminal:',f'sudo mlsk mail {a.action}')
    try:return turn_on() if a.action=='on' else test()
    except EOFError:return None
