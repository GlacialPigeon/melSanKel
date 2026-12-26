"""Core service: AutoKuma. One file describes the Compose project of this service."""
import catalogue as c

ID='autokuma'
LABEL='AutoKuma'
ORDER=30
CHANGELOG='https://github.com/BigBoot/AutoKuma/releases'
RESTART_ORDER = 7
STEP = 'kuma-connected'
STOP_FIRST = True
SETTINGS = ('monitors',)


def not_ready(env):
    if env.get('AUTOKUMA__KUMA__USERNAME') and env.get('AUTOKUMA__KUMA__PASSWORD'):
        return None
    return 'AutoKuma has no Uptime Kuma account yet. Create it with:', 'mlsk kuma-setup'


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    a=c.App('autokuma','AutoKuma','Monitoring','ghcr.io/bigboot/autokuma',mounts=['./data:/data','./monitors:/monitors:ro'],env={'AUTOKUMA__KUMA__URL':'http://mlsk-uptime-kuma:3001','AUTOKUMA__KUMA__USERNAME':'','AUTOKUMA__KUMA__PASSWORD':'','AUTOKUMA__DOCKER__ENABLED':'false','AUTOKUMA__STATIC_MONITORS':'/monitors','AUTOKUMA__FILES__ENABLED':'true','AUTOKUMA__ON_DELETE':'keep'},login='No separate interface. It signs in to Uptime Kuma with the account that melSanKel created; do not turn on two-step login for that account.',source='https://github.com/BigBoot/AutoKuma');a.notes.append('Uses static monitors only (no Docker socket is mounted). Two-step login on the Uptime Kuma account would stop AutoKuma from signing in.')
