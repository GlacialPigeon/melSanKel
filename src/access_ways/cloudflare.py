"""Access from outside with a tunnel to Cloudflare: chosen services open at their usual address, without an app and without open ports.

`cloudflared` (src/services/cloudflared.py) connects to Cloudflare by itself. Cloudflare sends it only the names from the list below, and
it passes them to Nginx Proxy Manager over HTTPS. Every other name ends in a 404 at Cloudflare. The token of the person is used here and
forgotten; the server keeps only the token of the tunnel itself, which can do nothing else."""
import json
import os
import time
import urllib.parse
import urllib.request
import uuid

import plugins
import shared_domain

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
CHANGE = ('Choose which services are open', 'Open one more or close one. You need a new Cloudflare token for this.')  # the menu of `mlsk access`
OFF = ('Turn off access through Cloudflare', 'No service is open on the internet any more. In your network everything works as before.')
REPORT = 'https://search.google.com/search-console'  # where the owner of a domain tells Google that a warning is wrong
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
        import catalogue
        refused, target, plan = self.api.wrong_domain(self.domain), tunnel + '.cfargotunnel.com', []
        for host in (*hosts, *closed):  # look at everything first, then change
            records = [record for record in self.call(f'/zones/{self.zone}/dns_records?' + urllib.parse.urlencode({'name': host, 'per_page': 100}), refused) or []
                       if record.get('type') in self.api.ADDRESS_TYPES]
            foreign = any(record.get('comment') != self.api.OURS for record in records)
            if foreign and host in hosts:
                raise self.Problem(self.api.foreign_record(host))
            if not foreign:
                plan.append((host, records))
        for host, records in plan:
            path = f'/zones/{self.zone}/dns_records'
            # In a domain that is in use no record leads every name here, so a closed service gets its own one back.
            home = {'type': 'A', 'content': catalogue.HOST, 'proxied': False} if shared_domain.saved() and host in closed else None
            keep = records[:1] if host in hosts or home else []
            for record in records[len(keep):]:
                self.call(f"{path}/{record['id']}", refused, 'DELETE')
            if host in hosts or home:
                body = {'name': host, 'ttl': 1, 'comment': self.api.OURS, **(home or {'type': 'CNAME', 'content': target, 'proxied': True})}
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


def opened():
    """The names that are open now, as the last change left them."""
    import cli.base as base
    from catalogue import read_env
    text = read_env(base.ROOT / SERVICE / '.env').get(plugins.get('services', SERVICE).OPEN, '')
    return [host for host in text.split(',') if host]


def targets():
    """{open name: where its record leads}. The address of the tunnel stands in its token; '' when it cannot be read."""
    import base64
    import cli.base as base
    from catalogue import read_env
    try:
        tunnel = json.loads(base64.b64decode(read_env(base.ROOT / SERVICE / '.env').get('TUNNEL_TOKEN', '')))['t']
        target = str(uuid.UUID(tunnel)) + '.cfargotunnel.com'
    except (ValueError, KeyError, TypeError, AttributeError):
        target = ''
    return dict.fromkeys(opened(), target)


def open_names():
    import catalogue
    import cli.base as base
    names = {host: name for name, host, _ in publishable(base.apps(), catalogue.DOMAIN)}
    return [names.get(host, host) for host in opened()]


def reach(names, everywhere=''):
    """From where the services open. Found on the Debian VM: every address opens at home, so all of them seemed to be on the internet."""
    from terminal_format import columns
    columns([('From the internet', ', '.join(names) or 'none'), ('Only in your network', 'all other services, also when they have the same domain' + everywhere)])


def choose_services(services, choose):
    """One or more. `choose` shows the numbered answers."""
    from terminal_format import blank_line
    blank_line()
    print_text('  Which services do you want to open from outside?')
    if len(services) > 1:
        print_text('  You can enter more numbers, for example 1 2.')
    return [services[number - 1] for number in choose(*(name for name, _, _ in services))]


def change_services(services, now):
    """The services that are open afterwards, or None when nothing changes. Only what changes is entered, so nothing closes by accident."""
    import interaction
    from terminal_format import blank_line, columns
    last, width = str(len(services) + 1), max(len(name) for name, _, _ in services)
    while True:
        for number, (name, host, _) in enumerate(services, 1):
            print_text(f"  [{number}] {name:<{width}}  {'open' if host in now else 'closed'}")
        print_text(f'  [{last}] Change nothing')
        blank_line()
        print_text('  Which ones do you want to change? An open one is closed, a closed one is opened.')
        if len(services) > 1:
            print_text('  You can enter more numbers, for example 1 2.')
        blank_line()
        picked = interaction.choices([str(number) for number in range(1, len(services) + 2)], alone=(last,))
        if last in picked:
            return None
        changed = [services[int(number) - 1] for number in picked]
        rows = [('Close', [name for name, host, _ in changed if host in now]), ('Open', [name for name, host, _ in changed if host not in now]),
                ('Stay open', [item[0] for item in services if item[1] in now and item not in changed])]
        blank_line()
        columns([(label, ', '.join(names)) for label, names in rows if names])
        blank_line()
        print_text('  [1] Yes, continue')
        print_text('  [2] Choose again')
        blank_line()
        answer = interaction.choice(('1', '2'))
        blank_line()
        if answer == '1':
            return [item for item in services if (item[1] in now) != (item in changed)]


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
    base.env_update(SERVICE, {'TUNNEL_TOKEN': '', plugins.get('services', SERVICE).OPEN: ''})
    if shared_domain.saved():  # its services get their records for the own network back at once
        import cli.proxy as proxy
        shared_domain.forget(base.ROOT)
        proxy.follow_names()
        return ''
    return 'Until then these services open in your network only on devices that use Pi-hole for DNS.'


def leads_to_https(host):
    """Whether somebody who comes with http:// is sent on to https://. None when nobody answers."""
    import http.client

    import domain_address
    for address in sorted(next((found for server in domain_address.PUBLIC if (found := domain_address.ask(server, host))), ())):
        connection = http.client.HTTPConnection(address, 80, timeout=10)
        try:
            connection.request('GET', '/', headers={'Host': host})
            reply = connection.getresponse()
            return reply.status in (301, 302, 307, 308) and (reply.getheader('Location') or '').startswith('https://')
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()
    return None


def taken_for(chosen, now):
    """[(service, sentence)] of what opens now and can be marked as dangerous by mistake."""
    import cli.base as base
    modules = {module.ID: module.TAKEN_FOR for module in plugins.load('services') if hasattr(module, 'TAKEN_FOR')}
    names = {app['hostname']: modules[app['slug']] for app in base.apps() if app['slug'] in modules}
    return [(item, names[item[1]]) for item in chosen if item[1] in names and item[1] not in now]


def without_risk(chosen, now):
    """With a website in the same domain the warning can reach it too, so the person decides for each such service. Nothing is recommended (112)."""
    import cli.proxy as proxy
    from terminal_format import blank_line, status
    if not shared_domain.saved():
        return chosen
    for item, sentence in taken_for(chosen, now):
        blank_line()
        status('', sentence + ' Your website uses the same domain and can get the warning too.', 'warning')
        if proxy.choose('Open it from outside', 'Keep it in your network only') == 2:
            chosen = [other for other in chosen if other != item]
    return chosen


def warn_everybody(services):
    """Before a login page is on the internet: what a person should turn on, and where."""
    from terminal_format import blank_line, columns, heading, status
    core = [(name, first) for name, _, (first, kind) in services if kind == 'info']
    if core:
        heading('OPEN TO EVERYONE')
        print_text('  Everyone on the internet can open the login pages of these services.')
        print_text('  We strongly recommend two-factor authentication. Turn it on here:')
        blank_line()
        columns(core, indent='    ')
        blank_line()
    for _, _, (first, kind) in services:
        if kind == 'warning':
            status('', first, kind)
            blank_line()


def token_steps():
    return ('Choose Create token, then Start from scratch, then Start with an Account policy',
            'Enter a name for the token, for example your domain name and "tunnel"',
            'Choose your account. Search for "tunnel" and select Edit at Cloudflare Tunnel. Close it with the X above the field.',
            'Choose Add new policy, then Zone policy. In the field "Select..." choose your domain. Search for "DNS" and select Edit at DNS. '
            'Close it with the X.',
            'At Token expiration choose 7 days. Leave everything else as it is.',
            'Choose Continue to summary, then Create Token',
            'Copy the token now, it is shown only once. Keep it until this is finished.')


def step():
    """The whole way: the services, the token, the tunnel, the records, and a look from outside. False when nothing was changed."""
    import catalogue
    import cli.base as base
    import cli.proxy as proxy
    import cli.services as services
    from interaction import ask
    from terminal_format import Progress, blank_line, status, web_address, wrapped
    available, now = publishable(base.apps(), catalogue.DOMAIN), opened()
    while True:
        chosen = change_services(available, now) if now else choose_services(available, proxy.choose_some)
        if chosen is None:
            return False
        chosen = without_risk(chosen, now)
        if chosen or now:
            break
        print_text('  Then nothing is open. Choose another service, or stop here.')
    if {item[1] for item in chosen} == {*now}:
        print_text('  Nothing was changed.')
        return False
    hosts = [host for _, host, _ in chosen]
    warn_everybody([item for item in chosen if item[1] not in now])
    if now:
        print_text('  This needs a new token. melSanKel uses it once and does not save it.')
    else:
        print_text('  Now melSanKel connects this server to Cloudflare, so no router ports are opened.')
        print_text('  The first token can only change your domain, so this needs a second token.')
        print_text('  melSanKel uses it once and does not save it.')
    web_address(SITE)
    blank_line()
    for number, line in enumerate(token_steps(), 1):
        wrapped(line, initial_indent=f'  {number}. ', subsequent_indent='     ')
    blank_line()
    problem_type, key = plugins.get('providers', PROVIDER).Problem, 'tunnel_token'
    closed = [host for host in dict.fromkeys([*(host for _, host, _ in available), *now]) if host not in hosts]
    while True:
        token = ask('Cloudflare API token', secret=True, key=key, check=lambda v: 'a token without line breaks is required.' if '\n' in v or '\r' in v else None)
        blank_line()
        try:
            account = Account(catalogue.DOMAIN, token)
            tunnel, secret = account.tunnel(hosts)
            base.env_update(SERVICE, {'TUNNEL_TOKEN': secret})
            services.start(SERVICE)  # Docker waits until it is connected
            status('', 'The tunnel to Cloudflare is connected', 'success')
            account.records(tunnel, hosts, closed)
            base.env_update(SERVICE, {plugins.get('services', SERVICE).OPEN: ','.join(hosts)})
            break
        except problem_type as problem:
            status('', str(problem), 'error')
        finally:
            token = secret = ''
        proxy.choose('Enter the token again')
        key = None  # a prepared answer (--answers) did not work, so now it is typed
    unsafe = []
    for host in hosts:
        while True:
            with Progress(f'Opening {host} from outside') as progress:
                found = wait_until_open(host)
                progress.clear()
            if found:
                status('', f'{host} opens from outside', 'success')
                if leads_to_https(host) is False:
                    unsafe.append(host)
                break
            status('', f'{host} does not open from outside yet. A new domain can need up to a day in Cloudflare', 'warning')
            if proxy.choose('Check again', 'Continue, I look at it later') == 2:
                break
    if unsafe:
        status('', 'An address with http:// does not lead to https:// here: ' + ', '.join(unsafe) + '\n'
               'In Cloudflare choose your domain, SSL/TLS, Edge Certificates, and turn on Always Use HTTPS.', 'warning')
    blank_line()
    reach([name for name, _, _ in chosen])
    if os.environ.get('MLSK_ACCESS') and any(host not in now for host in hosts):  # until now the name led to the address at home, and devices keep that for a while
        blank_line()
        print_text('  A device that opened one of these addresses shortly before can need up to 5 minutes.')
    for (name, _, _), sentence in taken_for(chosen, now) if not shared_domain.saved() else ():
        blank_line()
        wrapped(sentence + ' If that happens, tell Google that it is a mistake:', initial_indent='  ', subsequent_indent='  ')
        web_address(REPORT)
    if not now:
        blank_line()
        print_text('  Cloudflare may advise you to turn on Bot Fight Mode.')
        print_text('  Leave it off: it can block the apps on your phone and computer.')
    return True


