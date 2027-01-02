"""Core service: Uptime Kuma. One file describes the Compose project of this service."""
import catalogue as c
import certificates

ID='uptime-kuma'
LABEL='Uptime Kuma'
ORDER=20
FOR_IT = (3, '')  # a person with the role `it` may get its login (B42)
CHANGELOG='https://github.com/louislam/uptime-kuma/releases'
HOMEPAGE = ('Monitoring', 'uptime-kuma', 'Is everything running', 3)
RESTART_ORDER = 6
REPORTS_OTHERS = True
STEP = 'monitoring'
HOSTNAME='kuma'  # first part of the address; the domain follows


def logins(name, env, read, root):
    """AutoKuma holds the account that melSanKel created."""
    auto = read('autokuma')
    user, password = auto.get('AUTOKUMA__KUMA__USERNAME'), auto.get('AUTOKUMA__KUMA__PASSWORD')
    return [(name, (user, password))] if user and password else []



def after_restore(host):
    """A backup is made while the maintenance window is open, so the copy has it too: left open, no alert would ever go out."""
    host.maintenance(False)


def change_password(new):
    """AutoKuma signs in with it too."""
    import cli.base as base
    import cli.kuma as kuma
    import kuma_api
    env = c.read_env(base.ROOT / 'autokuma/.env')
    kuma_api.change_password(kuma._kuma_runner, env['AUTOKUMA__KUMA__USERNAME'], env['AUTOKUMA__KUMA__PASSWORD'], new)
    base.env_update('autokuma', {'AUTOKUMA__KUMA__PASSWORD': new})
    base.compose('autokuma', 'up', '-d', '--pull', 'never')


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    # K3: a second resolver, so that alerts can still leave when Pi-hole does not answer.
    a=c.App('uptime-kuma','Uptime Kuma','Monitoring','louislam/uptime-kuma',3001,['./data:/app/data'],{'UPTIME_KUMA_DB_TYPE':'sqlite'},login='The account is created automatically; its password is in Vaultwarden (entry "Uptime Kuma").',host='kuma',source='https://github.com/louislam/uptime-kuma');a.compose['services']['app']['dns']=[c.HOST,'9.9.9.9']
    certificates.trusted_in(a)  # it opens the addresses of the services
