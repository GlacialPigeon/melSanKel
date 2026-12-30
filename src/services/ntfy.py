"""Core service: ntfy. One file describes the Compose project of this service."""
import catalogue as c
import channels

ID='ntfy'
LABEL='ntfy'
ORDER=40
CHANGELOG='https://github.com/binwiederhier/ntfy/releases'
HOMEPAGE = ('Notifications', 'ntfy', 'Messages to phones', 8)
CHANGED_LOGINS = ('ntfy (phones)',)  # `mlsk ntfy-rotate` makes a new one
RESTART_ORDER = 5
STEP = 'ntfy-started'
FROM_OUTSIDE = 'not available'


def logins(name, env, read, root):
    """The owner, and the phones: they sign in as `reader`, which can only read the two topics (20.3).
    Before the users exist in ntfy itself, the values are placeholders and nothing is offered."""
    if not (root / 'ntfy/data/cache/.admin-initialized').exists():
        return []
    found = ((name, 'NTFY_ADMIN'), (name + ' (phones)', 'NTFY_READER'))
    return [(entry, (env[key + '_USER'], env[key + '_PASSWORD'])) for entry, key in found if env.get(key + '_USER') and env.get(key + '_PASSWORD')]


def monitor(address):
    """N4: the health endpoint says more than the front page."""
    return {'type': 'keyword', 'url': address + 'v1/health', 'keyword': '"healthy":true', 'accepted_statuscodes': ['200-299'],
            'description': 'melSanKel: ntfy health.'}


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    publisher_password=c.password()
    shared["ntfy_publisher_password"]=publisher_password
    a=c.App('ntfy','ntfy','Monitoring','binwiederhier/ntfy',80,['./data/cache:/var/cache/ntfy'],{'NTFY_BASE_URL':'https://ntfy.__MLSK_DOMAIN__','NTFY_BEHIND_PROXY':'true','NTFY_CACHE_FILE':'/var/cache/ntfy/cache.db','NTFY_AUTH_FILE':'/var/cache/ntfy/auth.db','NTFY_AUTH_DEFAULT_ACCESS':'deny-all','NTFY_ENABLE_LOGIN':'true','NTFY_CACHE_DURATION':'168h','NTFY_CACHE_STARTUP_QUERIES':'pragma journal_mode = WAL; pragma synchronous = normal; pragma temp_store = memory; pragma busy_timeout = 15000; vacuum;'},login='Users: __MLSK_ADMIN__ (management), publisher (sends the alerts) and reader (phones). Passwords in .env. Topics: lab-alerts and lab-info.',source='https://docs.ntfy.sh/config/');a.compose['services']['app']['command']=['serve']
    if not enabled(c.CHANNEL,()):a.env['RESTART_POLICY']='no'  # ntfy is not used when Telegram is the only channel; the container stays off
    a.env['NTFY_ADMIN_USER']='__MLSK_ADMIN__';a.env['NTFY_ADMIN_PASSWORD']=c.password()
    a.env['NTFY_PUBLISHER_USER']='publisher';a.env['NTFY_PUBLISHER_PASSWORD']=publisher_password
    a.env['NTFY_READER_USER']='reader';a.env['NTFY_READER_PASSWORD']=c.password()
    a.env['NTFY_UPSTREAM_BASE_URL']='https://ntfy.sh';a.compose['services']['app']['environment']['NTFY_UPSTREAM_BASE_URL']=c.ref('NTFY_UPSTREAM_BASE_URL')
    # Notifications in the browser, also with the page closed: `mlsk internal ntfy-init` lets ntfy make the keys. Each browser asks its owner first.
    for name,value in (('PUBLIC_KEY',''),('PRIVATE_KEY',''),('FILE','/var/cache/ntfy/webpush.db'),('EMAIL_ADDRESS','__MLSK_MAIL_FROM__')):
        a.env['NTFY_WEB_PUSH_'+name]=value;a.compose['services']['app']['environment']['NTFY_WEB_PUSH_'+name]=c.ref('NTFY_WEB_PUSH_'+name)
    a.notes.append('Three users: admin __MLSK_ADMIN__, publisher (write only, uses an access token) and reader (read only, for phones). Topics: lab-alerts (needs attention) and lab-info (information). Anonymous access is disabled. iOS upstream is ntfy.sh.')


def enabled(channel,outside):
    """ntfy is not part of the core when Telegram is the only notification channel."""
    return channels.uses(channel,'ntfy')
