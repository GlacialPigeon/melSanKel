"""Access from outside with a tunnel to Cloudflare: chosen services open at their usual address, without an app and without open ports.

`cloudflared` (src/services/cloudflared.py) connects to Cloudflare by itself. Cloudflare sends it only the names from the list below, and
it passes them to Nginx Proxy Manager over HTTPS. Every other name ends in a 404 at Cloudflare. The token of the person is used here and
forgotten; the server keeps only the token of the tunnel itself, which can do nothing else."""
import time
import urllib.parse
import urllib.request

import plugins

ID = 'cloudflare'
LABEL = 'Cloudflare'
ORDER = 10
PROVIDER = 'cloudflare'
NOTE = ('People open an address, nothing to install. You choose which services.\n'
        'Cloudflare can see the traffic of these services.')
MANUAL_STEP = 'the choice of the services and a second Cloudflare token'
STEP_NOTE = 'About 5 minutes. You choose the services and create a second token in Cloudflare.'
SECURITY = ('The services you chose are open on the internet, through Cloudflare', 'people open them from anywhere without an app',
            'Everybody can open their login pages')
SERVICE = 'cloudflared'
SITE = 'https://dash.cloudflare.com/profile/api-tokens'
WAIT, PAUSE = 90, 3
NO_PERMISSION = 'This token cannot create a tunnel. Add the permission Account, Cloudflare Tunnel, Edit.'


def tunnel_name(domain):
    return 'melSanKel ' + domain


def removal(domain):
    return f'delete the tunnel {tunnel_name(domain)} and the records that lead to it'


def configuration(hosts):
    """What Cloudflare passes on. The certificate of the proxy is checked with the name of the service."""
    return {'config': {'ingress': [*({'hostname': host, 'service': 'https://nginx-proxy-manager:443', 'originRequest': {'originServerName': host}} for host in hosts),
                                   {'service': 'http_status:404'}]}}


class Account:
    """The calls to Cloudflare with the second token. Every method raises `Problem` with one sentence for the person."""

    def __init__(self, domain, token, opener=urllib.request.urlopen):
        self.api, self.domain, self.token, self.opener = plugins.get('providers', PROVIDER), domain, token, opener
        self.Problem = self.api.Problem
        try:
            zone = self.api.zone(domain, token, opener)
            self.zone, self.name, self.account = zone['id'], zone['name'], zone['account']['id']
        except (OSError, ValueError, KeyError, TypeError):
            raise self.Problem(self.api.SILENT) from None
        if len(domain.split('.')) != len(self.name.split('.')):
            raise self.Problem(f'The free certificate of Cloudflare does not cover vault.{domain}, only names such as vault.{self.name}.')

    def call(self, path, refused, method='GET', body=None):
        try:
            status, answer = self.api.ask(path, self.token, self.opener, method, body)
        except (OSError, ValueError):
            raise self.Problem(self.api.SILENT) from None
        if status in (401, 403):
            raise self.Problem(refused)
        if status not in (200, 201):
            raise self.Problem(self.api.SILENT)
        return answer.get('result')

    def tunnel(self, hosts):
        """(ID, token of the tunnel). The tunnel of this server is used again, so there is never a second one."""
        base, name = f'/accounts/{self.account}/cfd_tunnel', tunnel_name(self.domain)
        found = self.call(base + '?' + urllib.parse.urlencode({'name': name, 'is_deleted': 'false'}), NO_PERMISSION)
        tunnel = next((item for item in found or [] if item.get('name') == name), None) \
            or self.call(base, NO_PERMISSION, 'POST', {'name': name, 'config_src': 'cloudflare'})
        self.call(f"{base}/{tunnel['id']}/configurations", NO_PERMISSION, 'PUT', configuration(hosts))
        return tunnel['id'], self.call(f"{base}/{tunnel['id']}/token", NO_PERMISSION)

    def records(self, tunnel, hosts, closed):
        """An own record for every open service, which wins over the one for all names. `closed`: those that are not open any more."""
        refused, target, plan = self.api.wrong_domain(self.domain), tunnel + '.cfargotunnel.com', []
        for host in (*hosts, *closed):  # look at everything first, then change
            records = [record for record in self.call(f'/zones/{self.zone}/dns_records?' + urllib.parse.urlencode({'name': host, 'per_page': 100}), refused) or []
                       if record.get('type') in self.api.ADDRESS_TYPES]
            foreign = any(record.get('comment') != self.api.OURS for record in records)
            if foreign and host in hosts:
                raise self.Problem(self.api.foreign_record(host))
            plan.append((host, [] if foreign else records))
        for host, records in plan:
            path = f'/zones/{self.zone}/dns_records'
            keep = records[:1] if host in hosts else []
            for record in records[len(keep):]:
                self.call(f"{path}/{record['id']}", refused, 'DELETE')
            if host in hosts:
                body = {'type': 'CNAME', 'name': host, 'content': target, 'ttl': 1, 'proxied': True, 'comment': self.api.OURS}
                self.call(f"{path}/{keep[0]['id']}" if keep else path, refused, 'PUT' if keep else 'POST', body)


def publishable(apps, domain):
    """[(name, address, (what the person does first, how important))] of what may be opened to the internet: the services that say so in
    their own file, and the applications of the user. Nothing that manages the server."""
    import app_registry
    modules = {module.ID: module for module in plugins.load('services') if hasattr(module, 'FROM_OUTSIDE')}
    found = [(app['name'], app['hostname'], (modules[app['slug']].FROM_OUTSIDE, 'info')) for app in apps if app['slug'] in modules]
    for app in apps:
        host = app.get('hostname') or ''
        if app_registry.is_user_app(app) and app['deployment'] == 'deployed' and host.count('.') == domain.count('.') + 1:
            found.append((app['name'] + ' (your own app)', host, (f"Everybody on the internet can open the login page of {app['name']}.\n"
                                                                  'Turn off open registration in it and use strong passwords.', 'warning')))
    return found


def choose_services(services, choose):
    """One or more. `choose` shows the numbered answers."""
    print_text('  Which services do you want to open from outside?')
    if len(services) > 1:
        print_text('  You can enter more numbers, for example 1 2.')
    return [services[number - 1] for number in choose(*(name for name, _, _ in services))]


def print_text(text):
    from terminal_format import output
    output(text)


def opens(host):
    """Asked at Cloudflare, not at home: this server knows its own names from /etc/hosts."""
    import domain_address
    import pinned_https
    for address in sorted(next((found for server in domain_address.PUBLIC if (found := domain_address.ask(server, host))), ())):
        try:
            if pinned_https.request(f'https://{host}/', address)[0] < 400:
                return True
        except OSError:
            pass
    return False


def wait_until_open(host, sleep=time.sleep):
    for _ in range(WAIT // PAUSE):
        if opens(host):
            return True
        sleep(PAUSE)
    return opens(host)


def turn_off():
    """The container goes and the token of the tunnel is forgotten, so nothing connects again. Returns what the person should know."""
    import cli.base as base
    base.compose(SERVICE, 'down')
    base.env_update(SERVICE, {'TUNNEL_TOKEN': ''})
    return 'Until then these services open in your network only on devices that use Pi-hole for DNS.'


def step():
    """The whole way: the services, the token, the tunnel, the records, and a look from outside."""
    import catalogue
    import cli.base as base
    import cli.proxy as proxy
    import cli.services as services
    from interaction import ask
    from terminal_format import Progress, blank_line, status, web_address
    available = publishable(base.apps(), catalogue.DOMAIN)
    chosen = choose_services(available, proxy.choose_some)
    hosts = [host for _, host, _ in chosen]
    for _, _, (first, kind) in chosen:
        if first:
            status('', first, kind) if kind == 'warning' else print_text('  ' + first)
            blank_line()
    print_text('  Create a second token in Cloudflare. It is used now and is not saved.')
    web_address(SITE)
    blank_line()
    for number, line in enumerate(('Choose Create Token, then Create Custom Token', 'Add the permission Account, Cloudflare Tunnel, Edit',
                                   'Add the permission Zone, DNS, Edit', f'Under Zone Resources choose only {catalogue.DOMAIN}'), 1):
        print_text(f'  {number}. {line}')
    blank_line()
    problem_type, key = plugins.get('providers', PROVIDER).Problem, 'tunnel_token'
    while True:
        token = ask('Cloudflare API token', secret=True, key=key, check=lambda v: 'a token without line breaks is required.' if '\n' in v or '\r' in v else None)
        blank_line()
        try:
            account = Account(catalogue.DOMAIN, token)
            tunnel, secret = account.tunnel(hosts)
            base.env_update(SERVICE, {'TUNNEL_TOKEN': secret})
            services.start(SERVICE)  # Docker waits until it is connected
            status('', 'The tunnel to Cloudflare is connected', 'success')
            account.records(tunnel, hosts, [host for _, host, _ in available if host not in hosts])
            break
        except problem_type as problem:
            status('', str(problem), 'error')
        finally:
            token = secret = ''
        proxy.choose('Enter the token again')
        key = None  # a prepared answer (--answers) did not work, so now it is typed
    for host in hosts:
        while True:
            with Progress(f'Opening {host} from outside') as progress:
                found = wait_until_open(host)
                progress.clear()
            if found:
                status('', f'{host} opens from outside', 'success')
                break
            status('', f'{host} does not open from outside yet. A new domain can need up to a day in Cloudflare', 'warning')
            if proxy.choose('Check again', 'Continue, I look at it later') == 2:
                break
