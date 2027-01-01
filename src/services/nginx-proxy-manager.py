"""Core service: Nginx Proxy Manager. One file describes the Compose project of this service."""
import catalogue as c

ID='nginx-proxy-manager'
LABEL='Nginx Proxy Manager'
ORDER=80
FOR_IT = (5, 'can send every address somewhere else')  # a person with the role `it` may get its login (B42)
CHANGELOG='https://github.com/NginxProxyManager/nginx-proxy-manager/releases'
HOMEPAGE = ('Network', 'nginx-proxy-manager', 'HTTPS addresses', 2)
CREDENTIALS = ('INITIAL_ADMIN_EMAIL', 'INITIAL_ADMIN_PASSWORD', None)
RESTART_ORDER = 2
STEP = 'dns-core'
PORTS = 'the addresses of all services'
HOSTNAME='proxy'  # first part of the address; the domain follows



def after_restore(host):
    """Applications that were added after the backup get their address again."""
    import cli.proxy
    cli.proxy.proxy_sync()


def change_password(new):
    import cli.base as base
    import cli.proxy
    client = cli.proxy.Npm()
    client.authenticate(timeout=60)  # asks for the login when somebody changed it there
    client.request('/users/me/auth', {'type': 'password', 'current': client.login['secret'], 'secret': new}, method='PUT')
    base.env_update(ID, {'INITIAL_ADMIN_EMAIL': client.login['identity'], 'INITIAL_ADMIN_PASSWORD': new})


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    a=c.App('nginx-proxy-manager','Nginx Proxy Manager','Network','jc21/nginx-proxy-manager',81,['./data:/data','./letsencrypt:/etc/letsencrypt'],{'INITIAL_ADMIN_EMAIL':c.ADMIN_EMAIL,'INITIAL_ADMIN_PASSWORD':c.password(),'DISABLE_IP_RANGES_FETCH':'true',**({'LE_STAGING':'true'} if c.TLS=='staging' else {})},login='Login for Nginx Proxy Manager: __MLSK_LE_EMAIL__ (this is not a mailbox); password in .env: INITIAL_ADMIN_PASSWORD. Required for automatic proxy and certificate setup.',host='proxy',source='https://github.com/NginxProxyManager/nginx-proxy-manager');a.compose['services']['app'].setdefault('ports',[]).extend(['127.0.0.1:${HOST_PORT}:81','${HOST_IP}:80:80','${HOST_IP}:443:443'])
