"""`mlsk outage-alarm`: a server that is off cannot tell anybody. Beszel calls an outside service every minute, and that service writes to the
person when the calls stop. Off until the person turns it on. The address of the check is private: whoever has it can keep the alarm quiet."""
import re, urllib.error, urllib.request
from terminal_format import Progress, blank_line, heading as _heading, status as _status
from terminal_format import output as print, command_block as _commands
from catalogue import read_env
from interaction import ask
import backup_manager
import history
import cli.registry as registry
import cli.base as base

SETUP,OFF='sudo mlsk outage-alarm setup','sudo mlsk outage-alarm off'

def _address_problem(value):
    return None if re.fullmatch(r'https://[^\s/]+/\S+',value) else 'copy the whole address, it starts with https://'

def _first_call(address,opener=None):
    """None when the outside service took the call, otherwise the reason. healthchecks.io answers 200 also to an address that it does not know."""
    request=urllib.request.Request(address,headers={'User-Agent':'melSanKel'})
    try:
        with (opener or urllib.request.build_opener()).open(request,timeout=15) as response:answer=response.read(200).decode('utf-8','replace')
    except urllib.error.HTTPError as error:return 'The service does not know this address.' if error.code in (404,410) else f'The service answered with HTTP {error.code}.'
    except (OSError,ValueError):return 'The service does not answer.'
    return 'The service does not know this address.' if 'not found' in answer.lower() else None

def _use(address):
    with base.no_line('Starting Beszel'),backup_manager.operation_lock():
        base.env_update('beszel',{'HEARTBEAT_URL':address})
        base.compose('beszel','up','-d','--wait','--wait-timeout','180','--pull','never')

def _is_on():
    return bool(read_env(base.ROOT/'beszel/.env').get('HEARTBEAT_URL'))

def setup():
    base.require_root()
    if 'HEARTBEAT_URL' not in (base.ROOT/'beszel/compose.yaml').read_text():
        base.abort('This installation was made before the alarm existed, so its Beszel cannot call an outside service.')
    _heading('ALARM FROM OUTSIDE')
    print('  When the server is off or has no internet, it cannot tell you. An outside service can: the server calls it every minute, '
          'and when the calls stop, the service writes to you.')
    blank_line()
    print('  1. Open https://healthchecks.io and make an account.')
    print('  2. Add a check: period 5 minutes, grace time 5 minutes.')
    print('  3. Copy its ping URL.')
    blank_line()
    print('  You will get an email when something is wrong.')
    print('  Want it in Telegram or another app too? Add it on their site, under Integrations.')
    if _is_on():
        blank_line();print('  The alarm is on already. A new address replaces the old one.')
    while True:
        blank_line()
        address=ask('Ping URL (Enter = not now)',optional=True,check=_address_problem)
        if not address:return
        with Progress('Calling the service') as progress:
            problem=_first_call(address);progress.clear()
        if not problem:break
        _status('',problem+' Copy the address again.','error')
    _use(address)
    history.add('alarm.on')
    _status('','The alarm is on. Turn it off: '+OFF,'success')

def off():
    base.require_root()
    if not _is_on():
        _status('','The alarm was off already','info');return
    _use('')
    history.add('alarm.off')
    _status('','The alarm is off','success')
    print('  Pause or delete the check at the outside service too, or it writes to you.')

def _setup(q):
    q.add_argument('action',nargs='?',choices=['setup','off'])

@registry.command('outage-alarm',setup=_setup,docker=True,rows=[('NOTIFICATIONS AND CHECKS',393,'mlsk outage-alarm','Shows whether the alarm from outside is on'),('NOTIFICATIONS AND CHECKS',394,SETUP,'An outside service writes to you when the server is off'),
                                                                 ('NOTIFICATIONS AND CHECKS',396,OFF,'Turn that alarm off')])
def _run(a):
    if a.action:return setup() if a.action=='setup' else off()
    if _is_on():
        _status('','The alarm from outside is on. Turn it off:','success');blank_line();_commands(OFF)
    else:
        _status('','The alarm from outside is off. Turn it on:','info');blank_line();_commands(SETUP)
