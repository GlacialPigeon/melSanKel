"""Core service: Uptime Kuma. One file describes the Compose project of this service."""
import catalogue as c

ID='uptime-kuma'
LABEL='Uptime Kuma'
ORDER=20
CHANGELOG='https://github.com/louislam/uptime-kuma/releases'
HOMEPAGE = ('Monitoring', 'uptime-kuma', 'Is everything running', 3)
RESTART_ORDER = 6
STEP = 'monitoring'
HOSTNAME='kuma'  # first part of the address; the domain follows


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    # K3: a second resolver, so that alerts can still leave when Pi-hole does not answer.
    c.App('uptime-kuma','Uptime Kuma','Monitoring','louislam/uptime-kuma',3001,['./data:/app/data'],{'UPTIME_KUMA_DB_TYPE':'sqlite'},login='The account is created automatically; its password is in Vaultwarden (entry "Uptime Kuma").',host='kuma',source='https://github.com/louislam/uptime-kuma').compose['services']['app']['dns']=[c.HOST,'9.9.9.9']
