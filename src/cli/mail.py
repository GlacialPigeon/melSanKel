"""`mlsk mail-devices`: a printer, a camera or another device at home sends its mail to Mailpit. Off until the person turns it on: then everybody in
the network can send, but nothing ever leaves this server."""
from terminal_format import blank_line, columns, status as _status
from terminal_format import output as print, command_block as _commands
from catalogue import read_env
import backup_manager
import cli.registry as registry
import cli.base as base

ON,OFF='sudo mlsk mail-devices on','sudo mlsk mail-devices off'
ONLY_HERE='127.0.0.1::1025'  # any free port, see services/mailpit.py

def _listens():
    return read_env(base.ROOT/'mailpit/.env').get('SMTP_PUBLISH')

def _listen(address):
    """Publish the port for mail on this address. When it cannot be (another program has it), everything is as it was."""
    before=_listens()
    if before is None:base.abort('This installation was made before Mailpit could take mail from devices.')
    start=lambda:base.compose('mailpit','up','-d','--wait','--wait-timeout','180','--pull','never')
    with base.no_line('Starting Mailpit'),backup_manager.operation_lock():
        base.env_update('mailpit',{'SMTP_PUBLISH':address})
        try:start()
        except RuntimeError:
            base.env_update('mailpit',{'SMTP_PUBLISH':before});start()
            raise

def _setup(q):
    q.add_argument('action',nargs='?',choices=['on','off'])

@registry.command('mail-devices',setup=_setup,docker=True,rows=[('NOTIFICATIONS AND CHECKS',397,ON,'A printer or a camera can send mail to this server'),
                                                                 ('NOTIFICATIONS AND CHECKS',398,OFF,'Turn that off')])
def _run(a):
    is_on=_listens() not in (None,ONLY_HERE)
    if a.action is None:
        _status('','Devices in your network '+('can' if is_on else 'cannot')+' send mail to this server. Turn it '+('off:' if is_on else 'on:'),'success' if is_on else 'info')
        blank_line();_commands(OFF if is_on else ON)
        return
    base.require_root()
    if a.action=='off':
        if not is_on:_status('','It was off already','info');return
        _listen(ONLY_HERE);_status('','Devices in your network can no longer send mail to this server','success')
        return
    _listen(base.HOST+':1025:1025')
    _status('','Devices in your network can send mail to this server','success')
    blank_line();columns([('Server',base.HOST),('Port','1025, without encryption and password')]);blank_line()
    print('  If the device wants a username and a password, write any. The username is shown beside its mail.')
    print('  The mail never leaves this server. Anyone in your network can send it.')
    print('  Turn it off: '+OFF)
