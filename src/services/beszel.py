"""Core service: Beszel. One file describes the Compose project of this service."""
import catalogue as c

ID='beszel'
LABEL='Beszel'
ORDER=60
FOR_IT = (2, '')  # a person with the role `it` may get its login (B42)
CHANGELOG='https://github.com/henrygd/beszel/releases'
HOMEPAGE = ('Monitoring', 'beszel', 'History of this server', 4)
CREDENTIALS = ('USER_EMAIL', 'USER_PASSWORD', None)
RESTART_ORDER = 9
STEP = 'beszel-started'
DOCKER_ACCESS = 'to show how much every container uses'


def change_password(new):
    import beszel_api
    import cli.base as base
    import notifications
    env = c.read_env(base.ROOT / ID / '.env')
    beszel_api.change_password(notifications.container_address('mlsk-' + ID, beszel_api.PORT), env['USER_EMAIL'], env['USER_PASSWORD'], new)
    base.env_update(ID, {'USER_PASSWORD': new})


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    # Beszel (36): history of the server. The first user comes from the environment of the hub; the system and the
    # key of the agent are set up by `mlsk internal beszel-setup` (B2). The agent starts only when it has the key (profile `agent`).
    a=c.App('beszel','Beszel','Monitoring','henrygd/beszel',8090,['./data/hub:/beszel_data','./data/socket:/beszel_socket'],{'APP_URL':'https://beszel.__MLSK_DOMAIN__','USER_EMAIL':c.ADMIN_EMAIL,'USER_PASSWORD':c.password(),
        # `mlsk outage-alarm`: without an address Beszel calls nobody. GET sends nothing about this server.
        'HEARTBEAT_URL':'','HEARTBEAT_METHOD':'GET','HEARTBEAT_INTERVAL':'60'},login='Sign in with __MLSK_LE_EMAIL__ (this is not a mailbox) and the password USER_PASSWORD from .env (it is also in Vaultwarden). Alerts are sent by melSanKel, not by Beszel.',source='https://beszel.dev/guide/getting-started')
    a.compose['services']['app']['healthcheck']={'test':['CMD','/beszel','health','--url','http://localhost:8090'],'interval':'30s','timeout':'5s','retries':3,'start_period':'20s'}
    agent=a.add('agent','henrygd/beszel-agent',mounts=['./data/agent:/var/lib/beszel-agent','./data/socket:/beszel_socket','/var/run/docker.sock:/var/run/docker.sock:ro'],env={'LISTEN':c.BESZEL_SOCKET,'KEY':''},net=False)
    agent.pop('networks');agent['network_mode']='host';agent['profiles']=['agent']
    agent['healthcheck']={'test':['CMD','/agent','health'],'interval':'30s','timeout':'5s','retries':3,'start_period':'20s'}
    a.env['COMPOSE_PROFILES']=''
    a.notes.append('The hub talks to the agent over a Unix socket; no port is published. The agent keeps docker.sock read only (accepted risk, 28.1).')
