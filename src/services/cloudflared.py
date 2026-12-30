"""Core service: the tunnel to Cloudflare, only when it is chosen for the access from outside (src/access_ways/cloudflare.py)."""
import catalogue as c

ID='cloudflared'
LABEL='Cloudflare Tunnel'
ORDER=110
CHANGELOG='https://github.com/cloudflare/cloudflared/releases'
RESTART_ORDER = 90
OPEN='OPEN_FROM_OUTSIDE'  # the names that are open, with commas between them; for `mlsk access`, the container does not need them
METRICS='127.0.0.1:2000'  # only inside the container, for the check below


def enabled(channel,outside):
    return 'cloudflare' in outside


def not_ready(env):
    return None if env.get('TUNNEL_TOKEN') else ('The tunnel to Cloudflare is not set up yet. Set it up with:','mlsk access')


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    a=c.App('cloudflared','Cloudflare Tunnel','Network','cloudflare/cloudflared',env={'TUNNEL_TOKEN':'',OPEN:''},login='No interface. What is open is in the Cloudflare dashboard; change it with: mlsk access',source='https://github.com/cloudflare/cloudflared')
    app=a.compose['services']['app']
    app['command']=['tunnel','--no-autoupdate','--metrics',METRICS,'run']
    # Healthy means connected. The image has no shell, so the program asks itself.
    app['healthcheck']={'test':['CMD','cloudflared','tunnel','--metrics',METRICS,'ready'],'interval':'30s','timeout':'10s','retries':5,'start_period':'60s'}
