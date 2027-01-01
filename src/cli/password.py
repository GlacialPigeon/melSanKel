"""`mlsk password change`: a new password for a service of the server."""
import cli.base as base
import cli.registry as registry
import cli.services as services
import service_password
from interaction import choice
from terminal_format import blank_line, command_block as _commands, status as _status
from terminal_format import output as print


def offered():
    return service_password.modules({app['slug'] for app in base.apps()})

def change(modules):
    """Changes them one after the other. Returns those that have a new password."""
    done=[]
    for module in modules:
        try:
            if not services.is_running(module.ID):raise RuntimeError('It is not running')
            with base.one_line(f'Changing the password of {module.LABEL}',f'{module.LABEL} has a new password',listed=len(modules)>1):service_password.change(base.ROOT,module)
            done.append(module)
        except service_password.PROBLEMS as error:
            _status('',f'{module.LABEL} keeps the old password: {service_reason(error)}','error')
    missed=[module for module in modules if module not in done]
    if missed:
        blank_line();print('  Try it again with:');blank_line()
        _commands(*(f'mlsk password change {module.ID}' for module in missed))
    return done

def service_reason(error):
    text=str(error).strip().splitlines()
    return text[0] if text else type(error).__name__

def _setup(p):
    p.add_argument('action',choices=['change']);p.add_argument('service',nargs='*')

@registry.command('password',also=('passwords','passwd'),docker=True, setup=_setup, rows=[('ACCOUNTS AND SERVICES', 349, 'mlsk password change SERVICE', 'Makes a new password for a service of the server, for example when somebody knows it who should not')])
def _run_password(a):
    found=offered();name=' '.join(a.service).strip().casefold()
    if name:
        chosen=[module for module in found if name in (module.ID,module.LABEL.casefold())]
        if not chosen:base.abort('melSanKel can change the password of: '+', '.join(module.ID for module in found))
    else:
        print('  Which service gets a new password?');blank_line()
        for number,module in enumerate(found,1):print(f'  [{number}] {module.LABEL}')
        print(f'  [{len(found)+1}] Cancel');blank_line()
        picked=int(choice([str(number) for number in range(1,len(found)+2)]))
        if picked==len(found)+1:
            print('  Nothing was changed.');return
        chosen=[found[picked-1]]
    if not change(chosen):raise SystemExit(1)
    base.save_in_vaultwarden('The new password')
