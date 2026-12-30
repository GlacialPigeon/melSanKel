"""Core service: Homepage. One file describes the Compose project of this service."""
import catalogue as c
import plugins

ID='homepage'
LABEL='Homepage'
ORDER=100
CHANGELOG='https://github.com/gethomepage/homepage/releases'
SETTINGS = ('config',)  # folders that are settings and not data, for the restore of a part
RESTART_ORDER = 10
STEP = 'homepage-started'
HOSTNAME='home'  # first part of the address; the domain follows


def before_start():
    import cli.services
    cli.services.homepage_repair(quiet=True)


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    # Homepage (41): the entry page. melSanKel writes config/services.yaml itself (homepage_sync); no Docker socket, no labels.
    a=c.App('homepage','Homepage','Dashboard','ghcr.io/gethomepage/homepage',3000,['./config:/app/config'],{'HOMEPAGE_ALLOWED_HOSTS':'home.__MLSK_DOMAIN__','PUID':str(c.USER_UID),'PGID':str(c.USER_GID)},login='No login. The page lists the core services; melSanKel keeps config/services.yaml up to date and keeps your own changes.',host='home',source='https://gethomepage.dev/')
    a.file('config/settings.yaml','title: melSanKel\nheaderStyle: clean\nstatusStyle: dot\nhideVersion: true\n',0o640)
    # How loaded the server is, and the pages that belong to it but are no services. No password is needed for any of them.
    a.file('config/widgets.yaml','- resources:\n    cpu: true\n    memory: true\n    disk: /\n    refresh: 10000\n',0o640)
    import homepage_sync  # it reads all services, this file too
    links=(('Router','mdi-router-network','http://'+c.ROUTER),*(way.LINK for way in c.ACCESS if hasattr(way,'LINK')),*((p.LABEL,p.ID,getattr(p,'HOME',p.SITE)) for p in (plugins.get('providers',c.PROVIDER),) if hasattr(p,'SITE')))
    a.file('config/bookmarks.yaml','- Links:\n'+''.join(homepage_sync.link_lines(*link) for link in links),0o640)
