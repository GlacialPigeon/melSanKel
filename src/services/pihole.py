"""Core service: Pi-hole. One file describes the Compose project of this service."""
import catalogue as c

ID='pihole'
LABEL='Pi-hole'
ORDER=70
FOR_IT = (1, '')  # a person with the role `it` may get its login (B42)
CHANGELOG='https://github.com/pi-hole/docker-pi-hole/releases'
HOMEPAGE = ('Network', 'pi-hole', 'DNS and ad blocking', 1)
CREDENTIALS = (None, 'FTLCONF_webserver_api_password', 'admin')
RESTART_ORDER = 1
STEP = 'dns-core'
SERVES_DNS = True
PORTS = 'names for your network'


FALLBACK_DNS = ('9.9.9.9', '149.112.112.112')


def container_dns(resolvers=None):
    """The servers Pi-hole's own container asks (it downloads its block lists with them, before it can answer anyone).

    The DNS servers of this network first, then public ones. Tailscale's 100.100.100.100 is left out: the host reaches
    it, a container does not, and Pi-hole would wait for block lists that never arrive (found on a machine that was
    reached over Tailscale). The server itself is left out too, since Pi-hole cannot ask itself while it starts."""
    import ipaddress
    import dns_upstream
    found = dns_upstream.host_resolvers() if resolvers is None else resolvers
    tailscale = ipaddress.ip_network('100.64.0.0/10')
    result = []
    for server in [*found, *FALLBACK_DNS]:
        if server == c.HOST or ipaddress.ip_address(server) in tailscale or server in result:
            continue
        result.append(server)
    return result[:3]


def extra_monitors(host, domain):
    """C3: a name is resolved through Pi-hole itself, so a stopped or broken DNS is reported."""
    return {'pihole-dns': {'type': 'dns', 'name': 'Pi-hole DNS', 'hostname': 'vault.' + domain, 'dns_resolve_server': host, 'port': 53,
                           'dns_resolve_type': 'A', 'interval': 60, 'max_retries': 2, 'active': True, 'description': 'melSanKel: Pi-hole answers DNS.',
                           'tag_names': [{'name': c.category_id('Network'), 'value': ''}]}}


def change_password(new):
    """Its page cannot change a password that comes from the settings."""
    import bot_device
    import notifications
    import service_password
    service_password.with_settings(ID, {'FTLCONF_webserver_api_password': new}, lambda: bot_device.pihole_blocking(notifications.container_address('mlsk-' + ID, 80), new))


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    a=c.App('pihole','Pi-hole','Network','pihole/pihole',80,['./data/pihole:/etc/pihole'],{'FTLCONF_dns_upstreams':'9.9.9.9;149.112.112.112','FTLCONF_dns_listeningMode':'ALL','FTLCONF_database_maxDBdays':'30','FTLCONF_misc_dnsmasq_lines':'address=/__MLSK_DOMAIN__/__MLSK_IP__','FTLCONF_webserver_api_password':c.password(),'FTLCONF_dhcp_active':'false'},login='Admin web interface: /admin/. Password in .env: FTLCONF_webserver_api_password.',path='/admin/',use_dns=False,source='https://docs.pi-hole.net/docker/configuration/');a.compose['services']['app'].setdefault('ports',[]).extend(['${HOST_IP}:53:53/tcp','${HOST_IP}:53:53/udp']);a.compose['services']['app']['dns']=container_dns()
    a.quick_start()
