"""Core service: What's Up Docker. One file describes the Compose project of this service."""
import catalogue as c
import core_images

ID='wud'
LABEL="What's Up Docker"
ORDER=50
FOR_IT = (6, 'can control the whole server')  # a person with the role `it` may get its login (B42)
CHANGELOG='https://github.com/getwud/wud/releases'
HOMEPAGE = ('Monitoring', 'si-docker', 'Updates for the services', 5)
CREDENTIALS = ('WUD_AUTH_ADMIN_USER', 'WUD_AUTH_ADMIN_PASSWORD', None)
RESTART_ORDER = 8
STEP = 'wud-started'
DOCKER_ACCESS = 'to install updates'


def change_password(new):
    """With another secret nobody stays signed in."""
    import cli.base as base
    import notifications
    import service_password
    import wud_api
    user = c.read_env(base.ROOT / ID / '.env')['WUD_AUTH_ADMIN_USER']
    service_password.with_settings(ID, {'WUD_AUTH_ADMIN_PASSWORD': new, 'WUD_AUTH_SESSION_SECRET': c.secret()},
                                   lambda: wud_api.fetch(notifications.container_address('mlsk-' + ID, wud_api.PORT), user, new))


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    # WUD (30.5, 44, 45): it updates the core services by hand (button RUN), including itself. Nothing updates on its own.
    wud_env={'WUD_WATCHER_LOCAL_WATCHBYDEFAULT':'false','WUD_WATCHER_LOCAL_WATCHALL':'true','WUD_WATCHER_LOCAL_CRON':c.WUD_SCAN,
             'WUD_WATCHER_LOCAL_WATCHEVENTS':'true','WUD_WATCHER_LOCAL_WATCHATSTART':'true',
             'WUD_AUTH_ADMIN_USER':'__MLSK_ADMIN__','WUD_AUTH_ADMIN_PASSWORD':c.password(),'WUD_AUTH_SESSION_SECRET':c.secret(),
             'WUD_TRIGGER_DOCKERCOMPOSE_MEL_AUTO':'false','WUD_TRIGGER_DOCKERCOMPOSE_MEL_ROLLBACK':'true',
             'WUD_TRIGGER_DOCKERCOMPOSE_MEL_SELFUPDATE':'true','WUD_TRIGGER_DOCKERCOMPOSE_MEL_SELFUPDATETIMEOUT':'180000',
             'WUD_TRIGGER_DOCKERCOMPOSE_MEL_STRICT_DIGEST':'true',
             # The old image goes when the new one is healthy; until then it is needed for the way back.
             'WUD_TRIGGER_DOCKERCOMPOSE_MEL_PRUNE':'true'}
    # The stack folders are mounted under the same path, so the Compose paths that Docker reports are valid inside WUD.
    a=c.App('wud',"What's Up Docker",'Docker','getwud/wud',3000,['./data:/store','/var/run/docker.sock:/var/run/docker.sock:ro',c.STACKS+':'+c.STACKS],wud_env,login='Sign in with __MLSK_ADMIN__ and the password from WUD_AUTH_ADMIN_PASSWORD in .env (it is also in Vaultwarden). Updates are started by you with the button RUN; notices use your selected channels.',source='https://getwud.app/')
    a.quick_start()
    # With the latest tag WUD compares the digest; a version filter has nothing to match (WUD 9.7.0, Docker.ts getTagCandidates).
    if core_images.MODE=='verified':a.compose['services']['app']['labels']['wud.tag.include']=c.WUD_OWN_TAGS
    a.compose['services']['app']['env_file']=['./notifications.env']
    a.file('notifications.env','',0o600)
