#!/usr/bin/env python3
"""`mlsk selftest`: end-to-end checks that only read the state of the system.

Every check ends as PASS, FAIL (with the reason), WARNING (works, but needs a look) or SKIPPED (does not apply).
Nothing is changed. Test messages for ntfy and Telegram are sent only with
`--notify`. The command does not run while a backup holds the operation lock.

Later branches add their own checks with `@check('Area')`; the report embeds
the same result (38.3).
"""
from __future__ import annotations

import http.client
import plugins
import json
import re
import socket
import ssl
import struct
import subprocess
import sys
import time
import urllib.error
from dataclasses import dataclass
from pathlib import Path

import access
import channels
import certificates
import checks_wait
import pinned_https

PASS, FAIL, SKIPPED, WARNING = 'PASS', 'FAIL', 'SKIPPED', 'WARNING'
SHOWN = {PASS: 'OK', FAIL: 'FAILED'}  # what the person reads: the words of `mlsk watch` and `mlsk doctor`
CERTIFICATE_MIN_DAYS = 14
BACKUP_MAX_AGE_DAYS = 7
# `mlsk selftest --notify` sends one message of each, quietest first (6.3).
TEST_LEVELS = ('info', 'recovery', 'warning', 'critical')
OK_STATUS = (200, 301, 302, 303, 307, 308, 401)
# Services that must answer with exactly this status (everything else: OK_STATUS).
EXPECTED_STATUS = {m.ID: m.EXPECTED_STATUS for m in plugins.load('services') if hasattr(m, 'EXPECTED_STATUS')}
TIMERS = ('melsankel-backup.timer', 'melsankel-watch.timer')
# The catalogue is removed (34): only these services may be listed or run as melSanKel containers.
CORE_SERVICES = tuple(m.ID for m in plugins.load('services'))


@dataclass
class Result:
    area: str
    name: str
    status: str
    detail: str = ''
    short: str = ''  # the same for the short form, where the parts of one area stand on one line; empty: the detail
    lines: tuple = ()  # the same for `--all`, one value per line; empty: the detail


NOT_FOUND = 'unknown addresses get a 404 page'
# The short form: the areas by subject, with the name a person knows. Below `Backups`, `Your applications` and `Test messages sent`
# every destination, application and channel has a row of its own. An area that is not here (a new check) stands under `Other`.
GROUPS = (
    ('Access', {'DNS': 'DNS', 'Certificate': 'Certificate', 'HTTPS': 'HTTPS', 'NPM': 'Proxy', 'Tailscale': 'Tailscale', 'Cloudflare': 'Cloudflare'}),
    ('Services', {'Vaultwarden': 'Vaultwarden', 'ntfy': 'ntfy', 'WUD': "What's Up Docker", 'Beszel': 'Beszel', 'Homepage': 'Homepage',
                  'Mailpit': 'Mailpit', 'Telegram': 'Telegram bot'}),
    ('Your applications', {'Applications': None}),
    ('Backups', {'Backup': None}),
    ('Server', {'System': 'System', 'Network': 'Address', 'Services': 'Containers', 'Host': 'Checks', 'Configuration': 'Settings',
                'Images': 'Images', 'Removal': 'Uninstall'}),
    ('Test messages sent', {'Notifications': None}),
)

# With `--all` every check has a row: the areas that hold many checks are groups of their own, with these names for the rows.
GROUPS_ALL = (('Access', ('DNS', 'Certificate')), ('HTTPS', ('HTTPS',)), ('Proxy', ('NPM',)), ('Tailscale', ('Tailscale',)), ('Cloudflare', ('Cloudflare',)))
ROWS_ALL = {'unknown name over HTTPS': 'Unknown name, HTTPS', 'unknown name over HTTP': 'Unknown name, HTTP',
            'server address over HTTP': 'Server address, HTTP', 'state': 'Connection', 'route': 'Route', 'key expiry': 'Key'}

CHECKS = []


def check(area):
    """Register a check: `fn(ctx)` returns a Result or a list of Results."""
    def register(function):
        CHECKS.append((area, function))
        return function
    return register


# ---------------------------------------------------------------------------
# Context: everything a check may touch, replaceable in offline tests
# ---------------------------------------------------------------------------

def dns_query(server, name, timeout=3.0):
    """A-record lookup straight against one DNS server (no resolver, no cache)."""
    ident = int(time.time() * 1000) & 0xFFFF
    header = struct.pack('!HHHHHH', ident, 0x0100, 1, 0, 0, 0)
    question = b''.join(bytes([len(part)]) + part.encode() for part in name.rstrip('.').split('.'))
    question += b'\x00' + struct.pack('!HH', 1, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(header + question, (server, 53))
        data, _ = sock.recvfrom(2048)
    if len(data) < 12 or struct.unpack('!H', data[:2])[0] != ident:
        raise OSError('Unexpected DNS answer.')
    if data[3] & 0x0F:
        return []
    answers = struct.unpack('!H', data[6:8])[0]
    position = 12
    while data[position] != 0:  # skip the question name
        position += data[position] + 1
    position += 5
    found = []
    for _ in range(answers):
        while data[position] & 0xC0 != 0xC0 and data[position] != 0:
            position += data[position] + 1
        position += 2 if data[position] & 0xC0 == 0xC0 else 1
        kind, _cls, _ttl, length = struct.unpack('!HHIH', data[position:position + 10])
        position += 10
        if kind == 1 and length == 4:
            found.append('.'.join(str(byte) for byte in data[position:position + 4]))
        position += length
    return found


def fetch(url, address, timeout=10):
    """HTTP status and body of a GET sent to this device's address, with normal certificate checking.

    The system resolver is not used: the device does not have to use Pi-hole itself.
    """
    return pinned_https.request(url, address, headers={'User-Agent': 'melsankel-selftest'}, timeout=timeout)


def plain_get(address, host, timeout=10):
    """(status, Location header) of a plain HTTP GET to this device's port 80 with this Host header; nothing is followed."""
    connection = http.client.HTTPConnection(address, 80, timeout=timeout)
    try:
        connection.request('GET', '/', headers={'Host': host, 'User-Agent': 'melsankel-selftest'})
        reply = connection.getresponse()
        reply.read(4096)
        return reply.status, reply.getheader('Location', '')
    except http.client.HTTPException as exc:
        raise OSError(exc.__class__.__name__) from exc
    finally:
        connection.close()


def certificate_days(host, name, timeout=10):
    """Days until the certificate served for `name` expires; verifies the chain."""
    context = certificates.context()
    with socket.create_connection((host, 443), timeout=timeout) as sock:
        with context.wrap_socket(sock, server_hostname=name) as tls:
            expires = ssl.cert_time_to_seconds(tls.getpeercert()['notAfter'])
    return (expires - time.time()) / 86400


def command(args, timeout=20):
    """(exit code, stdout) of a command; (127, '') when it is missing."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ''
    return result.returncode, result.stdout


class Context:
    def __init__(self, config, stacks, *, apps=(), dns=dns_query, http=None, plain=None,
                 certificate=certificate_days, run=command, clock=time.time, notify=None, token_valid=None, wud_triggers=None, beszel_state=None, journal_events=None, sleep=time.sleep):
        self.config = config
        self.stacks = Path(stacks)
        from app_registry import core_apps, is_user_app
        self.apps = core_apps(list(apps))  # user applications are not part of the core checks
        self.user_apps = sorted((entry for entry in apps if is_user_app(entry)), key=lambda entry: entry['slug'])  # their own rows (6.1)
        self.dns, self.certificate, self.run, self.clock = dns, certificate, run, clock
        self.http = http or (lambda url, timeout=10: fetch(url, self.host_ip, timeout))
        self.plain = plain or (lambda host, timeout=10: plain_get(self.host_ip, host, timeout))
        self.sleep = sleep
        self.send = notify  # callable(level, title, body, only) -> {channel: status}

        def default_token_valid():
            import notifications
            return notifications.ntfy_token_valid(self.stacks)
        self.token_valid = token_valid or default_token_valid

        def default_wud_triggers():
            import wud_api
            return wud_api.state(self.stacks)
        self.wud_triggers = wud_triggers or default_wud_triggers

        def default_beszel_state():
            import beszel_api
            import notifications
            from catalogue import read_env
            values = read_env(self.stacks / 'beszel/.env')
            hub = notifications.container_address('mlsk-beszel', beszel_api.PORT)
            if not hub:
                raise beszel_api.BeszelError('the hub is not reachable on the melSanKel network')
            token, _ = beszel_api.login(hub, values['USER_EMAIL'], values['USER_PASSWORD'])
            record = beszel_api.find_system(hub, token)
            return record.get('status', '') if record else None
        self.beszel_state = beszel_state or default_beszel_state

        def default_journal_events():
            import change_journal
            try:
                return change_journal._events()
            except (OSError, RuntimeError):
                return None  # the journal is readable by root only
        self.journal_events = journal_events or default_journal_events

    @property
    def domain(self):
        return self.config['domain']['name']

    @property
    def host_ip(self):
        return self.config['network']['host_ip']

    @property
    def channel(self):
        return self.config.get('notifications', {}).get('channel', 'ntfy')

    @classmethod
    def live(cls):
        from setup_config import load
        config = load(allow_stale=True)
        stacks = Path(config['paths']['stacks_dir'])
        try:
            apps = json.loads((stacks / '_lab/apps.json').read_text())
        except (OSError, ValueError):
            apps = []

        def send(level, title, body, only):
            import notifications
            return notifications.notify(level, title, body, strict=False, only=only)
        return cls(config, stacks, apps=apps, notify=send)


# ---------------------------------------------------------------------------
# Checks available on every installation
# ---------------------------------------------------------------------------

@check('DNS')
def dns_check(ctx):
    name = 'vault.' + ctx.domain
    try:
        addresses = ctx.dns(ctx.host_ip, name)
    except OSError as exc:
        return Result('DNS', name, FAIL, f'Pi-hole at {ctx.host_ip} did not answer ({exc.__class__.__name__}).')
    if ctx.host_ip in addresses:
        return Result('DNS', name, PASS, f'resolves to {ctx.host_ip} through Pi-hole', f'your addresses lead to {ctx.host_ip}', lines=(f'{name} leads to {ctx.host_ip}', 'answered by Pi-hole'))
    return Result('DNS', name, FAIL, f'resolves to {", ".join(addresses) or "nothing"}, expected {ctx.host_ip}')


@check('Certificate')
def certificate_check(ctx):
    name = 'vault.' + ctx.domain
    try:
        days = ctx.certificate(ctx.host_ip, name)
    except (OSError, ssl.SSLError, KeyError) as exc:
        return Result('Certificate', '*.' + ctx.domain, FAIL, f'not valid for {name}: {exc.__class__.__name__}')
    if days < CERTIFICATE_MIN_DAYS:
        return Result('Certificate', '*.' + ctx.domain, FAIL, f'expires in {days:.0f} days (renewal is due)')
    return Result('Certificate', '*.' + ctx.domain, PASS, f'valid, {days:.0f} days left', lines=(f'*.{ctx.domain} is valid for {days:.0f} days',))


def _answer(code):
    """What a good answer means: a number such as 401 looks like a fault, but the service asks for a login."""
    return ('answers, asks for a login' if code == 401 else 'answers, leads to its first page' if 300 <= code < 400 else 'answers') + f' ({code})'


@check('HTTPS')
def https_check(ctx):
    results = []
    for app in ctx.apps:
        if not app.get('always') or not app.get('url'):
            continue
        expected = EXPECTED_STATUS.get(app['slug'], OK_STATUS)
        try:
            code, _ = ctx.http(app['url'])
        except (OSError, ssl.SSLError, urllib.error.URLError) as exc:
            results.append(Result('HTTPS', app.get('name', app['slug']), FAIL, f'{app["url"]} unreachable ({exc.__class__.__name__})'))
            continue
        if code in expected:
            results.append(Result('HTTPS', app.get('name', app['slug']), PASS, _answer(code)))
        else:
            results.append(Result('HTTPS', app.get('name', app['slug']), FAIL, f'answers {code}, expected {"/".join(map(str, expected))}'))
    return results or Result('HTTPS', 'services', SKIPPED, 'no core services are listed yet')


@check('Applications')
def user_apps_check(ctx):
    """6.1: every application of the user: containers, DNS name and HTTPS answer. An application that is not deployed,
    or was stopped on purpose, is listed and skipped, never a failure."""
    import app_health
    import app_intent
    if not ctx.user_apps:
        return Result('Applications', 'your applications', SKIPPED, 'none added yet (add one with: sudo mlsk app wizard)', 'you have not added any', lines=('you have not added any', 'Add one: sudo mlsk app wizard'))
    results = []
    for app in ctx.user_apps:
        slug, name, state = app['slug'], app.get('name') or app['slug'], app.get('deployment')
        if state != 'deployed':
            results.append(Result('Applications', name, SKIPPED, f'not started yet ({state})'))
            continue
        if not app_intent.wanted(ctx.stacks, slug):
            results.append(Result('Applications', name, SKIPPED, 'stopped on purpose (mlsk start ' + slug + ' starts it)'))
            continue
        failure, found = app_health.problems(ctx.run, slug)
        if failure:
            results.append(Result('Applications', name + ' containers', FAIL, failure))
            continue
        if found:
            results.append(Result('Applications', name + ' containers', FAIL, ', '.join(found) + '. Look at: mlsk logs ' + slug))
        else:
            results.append(Result('Applications', name + ' containers', PASS, 'running', 'runs', lines=('its containers are running',)))
        hostname = app.get('hostname')
        if hostname and app.get('integrations', {}).get('dns'):
            try:
                addresses = ctx.dns(ctx.host_ip, hostname)
            except OSError as exc:
                results.append(Result('Applications', name + ' DNS', FAIL, f'Pi-hole did not answer ({exc.__class__.__name__})'))
            else:
                if ctx.host_ip in addresses:
                    results.append(Result('Applications', name + ' DNS', PASS, f'{hostname} resolves to {ctx.host_ip}', 'has its name', lines=(f'{hostname} leads to {ctx.host_ip}',)))
                else:
                    results.append(Result('Applications', name + ' DNS', FAIL,
                                          f'{hostname} resolves to {", ".join(addresses) or "nothing"}, expected {ctx.host_ip}'))
        if app.get('url'):
            try:
                code, _ = ctx.http(app['url'])
            except (OSError, ssl.SSLError, urllib.error.URLError) as exc:
                results.append(Result('Applications', name + ' HTTPS', FAIL, f'{app["url"]} unreachable ({exc.__class__.__name__})'))
            else:
                results.append(Result('Applications', name + ' HTTPS', PASS if code < 500 else FAIL,
                                      f'answers {code}' if code < 500 else f'answers {code}, the application has an error. Look at: mlsk logs {slug}', 'answers', lines=(_answer(code),)))
    return results


# A name that no proxy host has: the answer for it is the answer for every typo (24.8, N15).
UNKNOWN_NAME = 'melsankel-selftest-unknown'


@check('NPM')
def unknown_address_check(ctx):
    """Unknown names and the device address answer with a real 404; plain HTTP goes to HTTPS (38.3)."""
    if not ctx.apps:
        return Result('NPM', 'unknown addresses', SKIPPED, 'no core services are listed yet')
    import default_site
    name = UNKNOWN_NAME + '.' + ctx.domain
    results = []
    try:
        code, body = ctx.http('https://' + name + '/')
    except (OSError, ssl.SSLError, urllib.error.URLError) as exc:
        results.append(Result('NPM', 'unknown name over HTTPS', FAIL,
                              f'no answer for {name} ({exc.__class__.__name__}). Run: mlsk repair proxy'))
    else:
        if code != 404:
            results.append(Result('NPM', 'unknown name over HTTPS', FAIL, f'answers {code}, expected 404. Run: mlsk repair proxy'))
        elif "DOESN'T EXIST HERE" in body:
            results.append(Result('NPM', 'unknown name over HTTPS', PASS, 'answers 404 with the melSanKel page', NOT_FOUND, lines=('answers with the 404 page of melSanKel',)))
        else:
            results.append(Result('NPM', 'unknown name over HTTPS', PASS, 'answers 404 (with a page of your own)', NOT_FOUND, lines=('answers with a 404 page of your own',)))
    try:
        code, _ = ctx.plain(ctx.host_ip)
    except OSError as exc:
        results.append(Result('NPM', 'server address over HTTP', FAIL, f'no answer from port 80 ({exc.__class__.__name__})'))
    else:
        if code == 404:
            results.append(Result('NPM', 'server address over HTTP', PASS, 'answers 404', NOT_FOUND))
        else:
            results.append(Result('NPM', 'server address over HTTP', FAIL,
                                  f'answers {code}, expected 404 (NPM default site is not "{default_site.DEFAULT_SITE}"). Run: mlsk repair proxy'))
    try:
        code, location = ctx.plain(name)
    except OSError as exc:
        results.append(Result('NPM', 'unknown name over HTTP', FAIL, f'no answer from port 80 ({exc.__class__.__name__})'))
    else:
        if code in (301, 302, 307, 308) and location.startswith('https://'):
            results.append(Result('NPM', 'unknown name over HTTP', PASS, 'goes to HTTPS, which answers 404', NOT_FOUND))
        else:
            results.append(Result('NPM', 'unknown name over HTTP', FAIL, f'answers {code}, expected a redirect to HTTPS. Run: mlsk repair proxy'))
    return results


@check('Host')
def host_check(ctx):
    """The result of `mlsk watch`: the timer ran lately and nothing is open (disk, temperature, memory, SMART, ...)."""
    import watch
    state = watch.load_state(ctx.stacks)
    last = state.get('last_run')
    if not last:
        return Result('Host', 'checks', SKIPPED, 'the timer has not run yet (it starts ten minutes after the installation)')
    age = (ctx.clock() - last) / 60
    results = []
    if age > 20 and watch.waits_after_boot(last, ctx.clock()):
        results.append(Result('Host', 'timer', PASS, watch.BEFORE_RESTART, 'every 5 minutes', lines=('last run ' + watch.BEFORE_RESTART,)))
    elif age > 20 and checks_wait.waiting(ctx.clock()):
        results.append(Result('Host', 'timer', PASS, checks_wait.SAID, 'every 5 minutes', lines=(f'last run {watch.minutes_ago(age)}', checks_wait.SAID)))
    elif age > 20:
        results.append(Result('Host', 'timer', FAIL, f'the host checks last ran {watch.minutes_ago(age)} (every 5 minutes expected). Look at: systemctl status melsankel-watch.timer'))
    else:
        results.append(Result('Host', 'timer', PASS, f'ran {watch.minutes_ago(age)}', 'every 5 minutes', lines=(f'last run {watch.minutes_ago(age)}',)))
    open_alerts = [alert for alert in watch.open_alerts(state) if alert[0] != 'vault-logins']  # it stands at Vaultwarden
    for level, status in (('critical', FAIL), ('warning', WARNING)):
        names = [key for key, kind, _, _ in open_alerts if kind == level]
        if names:
            titles = dict.fromkeys(watch.alert_title(key, level) for key in names)
            which = 'See which one with' if names in (['units'], ['apps'], ['restarts']) else 'See'
            results.append(Result('Host', 'checks', status, '; '.join(titles) + f'. {which}: mlsk watch', lines=(*titles, f'{which}: mlsk watch')))
    if not open_alerts:
        results.append(Result('Host', 'checks', PASS, 'no open alert'))
    return results


@check('Telegram')
def telegram_bot_check(ctx):
    """The bot is on and its service runs (21). Off is a choice, not a fault."""
    import telegram_bot
    import telegram_setup
    values = telegram_bot.settings(ctx.stacks)
    if not values['enabled']:
        return Result('Telegram', 'bot', SKIPPED, 'the bot is off (turn it on with: sudo mlsk telegram bot enable)', 'off', lines=('off', 'Turn it on: sudo mlsk telegram bot enable'))
    code, _ = ctx.run(['systemctl', 'is-active', telegram_setup.SERVICE])
    if code != 0:
        return Result('Telegram', 'bot', FAIL, 'the bot is on but its service does not run. Try: sudo mlsk telegram bot enable. Details: systemctl status ' + telegram_setup.SERVICE)
    return Result('Telegram', 'bot', PASS, 'running; actions ' + ('on' if values['actions'] else 'off'), lines=('running', 'actions are ' + ('on' if values['actions'] else 'off')))


@check('Services')
def core_services_check(ctx):
    if not ctx.apps:
        return Result('Services', 'core only', SKIPPED, 'no core services are listed yet')
    code, output = ctx.run(['docker', 'ps', '-a', '--filter', 'label=io.melsankel.managed=true',
                            '--format', '{{.Label "io.melsankel.app"}}'])
    containers = {line.strip() for line in output.splitlines() if line.strip()} if code == 0 else set()
    own = {app['slug'] for app in ctx.user_apps}  # applications of the user are checked in their own rows
    extra = sorted(({app.get('slug', '?') for app in ctx.apps} | containers) - set(CORE_SERVICES) - own)
    if extra:
        return Result('Services', 'core only', FAIL, 'not a core service: ' + ', '.join(extra))
    return Result('Services', 'core only', PASS, f'{len(ctx.apps)} core services listed, no other melSanKel containers', f'only the {len(ctx.apps)} core services', lines=(f'{len(ctx.apps)} core services, no others',))


@check('System')
def system_check(ctx):
    """The system and the processor are the ones the installation was made on, and melSanKel supports them (R13)."""
    import os_support
    found = os_support.current()
    if found['status'] == 'unsupported':
        return Result('System', 'operating system', FAIL, os_support.refusal(found).replace(' Nothing was changed.', ''))
    saved = ctx.config.get('system', {}).get('os_codename', '')
    if saved and saved != found['codename']:
        return Result('System', 'operating system', FAIL,
                      f'the release changed from {saved} to {found["codename"]} after the installation. The package sources of Docker and Tailscale were chosen for {saved}')
    how = {'supported': 'supported', 'derivative': 'supported (based on a supported release)',
           'untested': 'not on the list of tested systems; you confirmed it in the setup'}[found['status']]
    return Result('System', 'operating system', PASS, f'{found["found"]}: {how}', found['found'] + ('' if how == 'supported' else ', ' + how), lines=(found['found'], how))


@check('Removal')
def removal_check(ctx):
    """The journal holds what `bash install.sh uninstall` needs to take back every change exactly (U2, U4, U8)."""
    events = ctx.journal_events()
    if events is None:
        return Result('Removal', 'records', SKIPPED, 'the journal can only be read as root. Run: sudo mlsk selftest')
    if not events:
        return Result('Removal', 'records', SKIPPED, 'nothing has been changed on this server yet')
    from rollback_host import managed_packages
    ours = managed_packages(events)
    missing = []
    if not any(e.get('kind') == 'apt_baseline' for e in events):
        missing.append('the package state before the first install')
    if 'tailscale' in ours and not any(e.get('kind') == 'tailscale_prefs' for e in events):
        missing.append('the Tailscale settings before they were changed')
    if any(e.get('kind') == 'bitwarden_cli' and e.get('status') == 'applied' for e in events) \
            and not any(e.get('kind') == 'dir_before' and e.get('path') == '/root/.npm' for e in events):
        missing.append('whether the npm cache existed before')
    if missing:
        return Result('Removal', 'records', FAIL, 'missing in the journal: ' + '; '.join(missing)
                      + '. Without them the removal cannot take everything back')
    import change_journal
    unknown = change_journal.not_recognised(events)
    if unknown:
        return Result('Removal', 'folders', FAIL, 'melSanKel does not recognise its own folders: ' + ', '.join(unknown) + '. The removal would leave them. Make a report: bash install.sh report')
    return Result('Removal', 'records', PASS, f'{len(events)} records; the removal can take back the packages, Tailscale settings and folders', f'{len(events)} changes are recorded and can be taken back', lines=(f'{len(events)} changes are recorded', 'packages, Tailscale settings and folders can be taken back'))


@check('Images')
def images_check(ctx):
    """Every core service runs a pinned image, and the pins were read from the registry (20.2, 30.6)."""
    import core_images
    import yaml
    if ctx.config.get('images', {}).get('mode') == 'latest':
        why = 'the latest versions were chosen at the installation, so nothing is pinned. Updates come from What\'s Up Docker'
        return Result('Images', 'pinned', SKIPPED, why, 'the newest versions are used, nothing is pinned', lines=('the newest versions are used, nothing is pinned', "Updates come from What's Up Docker"))
    results = []
    loose = []
    for app in ctx.apps:
        try:
            model = yaml.safe_load((ctx.stacks / app['slug'] / 'compose.yaml').read_text())
        except (OSError, ValueError, yaml.YAMLError):
            return [Result('Images', 'compose files', FAIL, f'the Compose file of {app.get("slug", "?")} cannot be read')]
        for name, service in (model.get('services') or {}).items():
            if '@sha256:' not in str(service.get('image', '')):
                loose.append(app['slug'] + '/' + name)
    if not ctx.apps:
        results.append(Result('Images', 'pinned', SKIPPED, 'no core services are listed yet'))
    elif loose:
        results.append(Result('Images', 'pinned', FAIL, 'no digest in the image of ' + ', '.join(loose) + '. Run: sudo mlsk repair files'))
    else:
        results.append(Result('Images', 'pinned', PASS, 'every core image has a version and a digest', 'every image is pinned'))
    try:
        waiting = core_images.unverified(core_images.load(ctx.stacks / '_lab/image_audit.json'))
    except (OSError, ValueError):
        return results + [Result('Images', 'pins', FAIL, 'the list of pinned images cannot be read')]
    if waiting:
        results.append(Result('Images', 'pins', FAIL, 'not read from the registry yet: ' + ', '.join(waiting)
                              + '. Run: bash install.sh pin-images'))
    else:
        results.append(Result('Images', 'pins', PASS, 'versions and digests were read from the registry', 'every image is pinned'))
    return results


@check('ntfy')
def ntfy_check(ctx):
    if not channels.uses(ctx.channel, 'ntfy'):
        return Result('ntfy', 'health', SKIPPED, 'ntfy is not a selected channel')
    url = f'https://ntfy.{ctx.domain}/v1/health'
    try:
        code, body = ctx.http(url)
    except (OSError, ssl.SSLError, urllib.error.URLError) as exc:
        return Result('ntfy', 'health', FAIL, f'{url} unreachable ({exc.__class__.__name__})')
    if code == 200 and '"healthy":true' in body.replace(' ', ''):
        health = Result('ntfy', 'health', PASS, 'reports healthy', 'accepts messages', lines=('works',))
    else:
        health = Result('ntfy', 'health', FAIL, f'answers {code} without "healthy": true')
    return [health, _ntfy_token(ctx)]


def _ntfy_token(ctx):
    """The token melSanKel publishes with must match the users of ntfy (N3, N10)."""
    from catalogue import read_env
    try:
        token = read_env(ctx.stacks / 'ntfy/.env').get('NTFY_PUBLISHER_TOKEN', '')
    except OSError:
        token = ''
    if not token:
        return Result('ntfy', 'publisher token', FAIL, 'there is none yet. Run: mlsk internal ntfy-init')
    if ctx.token_valid():
        return Result('ntfy', 'publisher token', PASS, 'accepted by ntfy', 'accepts messages', lines=('accepts messages from melSanKel',))
    return Result('ntfy', 'publisher token', FAIL, 'ntfy does not accept it (after a restore or a reset of ntfy). Run: mlsk internal ntfy-init')


@check('WUD')
def wud_check(ctx):
    """WUD accepts the saved login and runs the update trigger and the notices of the selected channel (W1, 44, 45)."""
    import wud_api
    try:
        found = ctx.wud_triggers()
    except wud_api.WudError as exc:
        return Result('WUD', 'login and triggers', FAIL, str(exc))
    missing = [name for name in wud_api.expected_triggers(ctx.channel) if name not in found]
    if missing:
        return Result('WUD', 'login and triggers', FAIL, 'not running: ' + ', '.join(missing) + '. Run: mlsk internal wud-setup')
    return Result('WUD', 'login and triggers', PASS, 'the login works; the update trigger and the notices of the selected channel run', 'the login works, updates are reported', lines=('the login works', 'the update button works', 'updates are reported'))


@check('Beszel')
def beszel_check(ctx):
    """The hub accepts its saved login and sees the agent of this server (B2, B3)."""
    import beszel_api
    if not (ctx.stacks / 'beszel/.env').exists():
        return Result('Beszel', 'hub and agent', SKIPPED, 'Beszel is not set up yet')
    try:
        state = ctx.beszel_state()
    except beszel_api.BeszelError as exc:
        return Result('Beszel', 'hub and agent', FAIL, str(exc) + ' Look at: mlsk logs beszel')
    except (OSError, KeyError):
        return Result('Beszel', 'hub and agent', SKIPPED, 'Beszel is not running')
    if state is None:
        return Result('Beszel', 'hub and agent', FAIL, 'the hub does not list this server yet. Run: mlsk internal beszel-setup')
    if state != 'up':
        return Result('Beszel', 'hub and agent', FAIL, 'the hub does not see the agent (status: ' + (state or 'unknown') + '). Run: mlsk internal beszel-setup')
    return Result('Beszel', 'hub and agent', PASS, 'the login works and the hub sees this server', 'sees this server', lines=('the login works', 'sees this server'))


@check('Homepage')
def homepage_check(ctx):
    """The page has its entries; a refused update is reported with its reason (41.1)."""
    import json
    import yaml
    path = ctx.stacks / 'homepage/config/services.yaml'
    if not (ctx.stacks / 'homepage').exists():
        return Result('Homepage', 'entries', SKIPPED, 'Homepage is not set up yet')
    try:
        document = yaml.safe_load(path.read_text(encoding='utf-8')) or []
    except FileNotFoundError:
        return Result('Homepage', 'entries', FAIL, 'services.yaml does not exist yet. Run: mlsk repair homepage')
    except (OSError, yaml.YAMLError):
        return Result('Homepage', 'entries', FAIL, 'services.yaml cannot be read, so melSanKel leaves it as it is (details: '
                      + str(ctx.stacks / '_lab/homepage-sync.json') + '). Fix the file, then run: mlsk repair homepage')
    try:
        diagnostics = json.loads((ctx.stacks / '_lab/homepage-sync.json').read_text())
    except (OSError, ValueError):
        diagnostics = {}
    if diagnostics.get('status') == 'refused':
        return Result('Homepage', 'entries', FAIL, 'left as it is: ' + diagnostics.get('reason', '') + '. Retry with: mlsk repair homepage')
    count = sum(len(content) for group in document if isinstance(group, dict) for content in group.values() if isinstance(content, list))
    if not count:
        return Result('Homepage', 'entries', FAIL, 'services.yaml has no entries. Run: mlsk repair homepage')
    return Result('Homepage', 'entries', PASS, str(count) + ' entries')


@check('Vaultwarden')
def vault_check(ctx):
    """New accounts are closed unless a window with an end time is open (11.4, R3)."""
    import time
    import vault_admin
    from catalogue import read_env
    try:
        values = read_env(ctx.stacks / 'vaultwarden/.env')
    except OSError:
        return Result('Vaultwarden', 'registration', SKIPPED, 'Vaultwarden is not set up yet')
    if values.get('SIGNUPS_ALLOWED') != 'true':
        return Result('Vaultwarden', 'registration', PASS, 'closed; only you can add people (mlsk people)', 'new accounts are closed', lines=('new accounts are closed', 'Add people: mlsk people'))
    until = vault_admin.read_window(ctx.stacks)
    if until is not None and until > ctx.clock():
        return Result('Vaultwarden', 'registration', PASS, 'open for new accounts until ' + time.strftime('%H:%M', time.localtime(until)))
    return Result('Vaultwarden', 'registration', FAIL, 'new accounts are allowed without an end time. Run: mlsk vault signups close')


@check('Vaultwarden')
def vault_logins_check(ctx):
    """melSanKel made new passwords and nobody signed in to save them there (130). Nothing is said when all are saved."""
    import app_registry
    import vault_sync
    unsaved = ', '.join(vault_sync.not_saved(ctx.stacks, app_registry.names(ctx.stacks)))
    return [Result('Vaultwarden', 'new passwords', WARNING, f'not saved there yet: {unsaved}. Save them: mlsk vault sync')] if unsaved else []


@check('Mailpit')
def mailpit_webhook_check(ctx):
    """New mail is announced on lab-info (23.2); only with an ntfy that can leave the mail text out."""
    from catalogue import read_env
    if not channels.uses(ctx.channel, 'ntfy'):
        return Result('Mailpit', 'new mail notice', SKIPPED, 'ntfy is not a selected channel')
    try:
        values = read_env(ctx.stacks / 'mailpit/.env')
    except OSError:
        return Result('Mailpit', 'new mail notice', SKIPPED, 'Mailpit is not set up yet')
    if values.get('MP_WEBHOOK_URL'):
        return Result('Mailpit', 'new mail notice', PASS, 'sender and subject go to ntfy, topic lab-info', 'reports new mail to ntfy', lines=('reports new mail to ntfy, topic lab-info', 'only the sender and the subject'))
    return Result('Mailpit', 'new mail notice', SKIPPED, 'off: the pinned ntfy is not a version that can keep the mail text out (2.14 or newer)')


@check('Backup')
def backup_check(ctx):
    import backup_settings
    from terminal_format import format_age
    results = []
    try:
        chosen = backup_settings.selected(backup_settings.load(ctx.stacks / '_lab/backup-settings.json'))
    except (OSError, RuntimeError):
        chosen = None
    if chosen is None:
        results.append(Result('Backup', 'destinations', FAIL, 'the backup settings are missing or damaged. Run: mlsk backup configure'))
    elif not chosen:
        results.append(Result('Backup', 'destinations', SKIPPED, 'backups are not set up on purpose. Add a destination with: mlsk backup configure'))
    else:
        try:
            saved = json.loads((ctx.stacks / '_lab/backup-result.json').read_text())
        except (OSError, ValueError):
            saved = {}
        for name in chosen:
            label = backup_settings.LABELS[name]
            verified = saved.get('last_success', {}).get(name)
            if not verified:
                results.append(Result('Backup', label, FAIL, 'no verified backup is recorded yet. Run: sudo mlsk backup now'))
                continue
            age = (ctx.clock() - verified) / 86400
            if age > BACKUP_MAX_AGE_DAYS:
                results.append(Result('Backup', label, FAIL, f'the last verified backup was made {format_age(ctx.clock() - verified)} (limit: {BACKUP_MAX_AGE_DAYS} days)'))
            else:
                results.append(Result('Backup', label, PASS, 'verified ' + format_age(ctx.clock() - verified)))
    inactive = []
    for timer in TIMERS:
        if timer == 'melsankel-backup.timer' and not chosen:
            continue
        code, _ = ctx.run(['systemctl', 'is-active', '--quiet', timer])
        if code != 0:
            inactive.append(timer)
    if inactive:
        results.append(Result('Backup', 'timers', FAIL, 'not active: ' + ', '.join(inactive)))
    else:
        results.append(Result('Backup', 'timers', PASS, 'all melSanKel timers are active', 'active', lines=('active',)))
    code, _ = ctx.run(['systemctl', 'is-enabled', '--quiet', 'melsankel-boot.service'])
    if code != 0:
        results.append(Result('Backup', 'start order', FAIL, 'the start order after a restart is not enabled. Run: bash install.sh continue'))
    else:
        results.append(Result('Backup', 'start order', PASS, 'Pi-hole starts first after a restart'))
    return results


@check('Tailscale')
def tailscale_check(ctx):
    if not access.uses(ctx.config, 'tailscale'):
        return Result('Tailscale', 'state', SKIPPED, 'Tailscale is not used')
    code, out = ctx.run(['tailscale', 'status', '--json'])
    if code != 0:
        return Result('Tailscale', 'state', FAIL, 'tailscale did not report a status')
    try:
        status = json.loads(out)
    except ValueError:
        return Result('Tailscale', 'state', FAIL, 'tailscale status could not be read')
    results = []
    state = status.get('BackendState')
    results.append(Result('Tailscale', 'state', PASS if state == 'Running' else FAIL, f'backend is {state}', 'connected', lines=('running',)))
    me = status.get('Self') or {}
    route = ctx.host_ip + '/32'
    routes = me.get('PrimaryRoutes') or []
    results.append(Result('Tailscale', 'route', PASS if route in routes else FAIL,
                          f'{route} is approved' if route in routes else f'{route} is not approved in Tailscale Admin', 'route approved'))
    expiry = me.get('KeyExpiry')
    results.append(Result('Tailscale', 'key expiry', PASS if not expiry else FAIL,
                          'key does not expire' if not expiry else f'key expires {expiry}', lines=('does not expire',)))
    return results


@check('Cloudflare')
def cloudflare_check(ctx):
    """Every open service as somebody on the internet reaches it. Found on the Debian VM: http:// stayed http:// and nothing said so."""
    if not access.uses(ctx.config, 'cloudflare'):
        return Result('Cloudflare', 'open services', SKIPPED, 'Cloudflare is not used')
    way = plugins.get('access_ways', 'cloudflare')
    hosts = way.opened()
    if not hosts:
        return Result('Cloudflare', 'open services', SKIPPED, 'no service is open')
    results = []
    for host in hosts:
        if not way.opens(host):
            results.append(Result('Cloudflare', host, FAIL, 'does not open from outside. Look at: mlsk logs cloudflared'))
        elif way.leads_to_https(host) is False:
            results.append(Result('Cloudflare', host, FAIL, 'http:// does not lead to https://. In Cloudflare choose your domain, SSL/TLS, Edge Certificates, and turn on Always Use HTTPS'))
        else:
            results.append(Result('Cloudflare', host, PASS, 'opens from outside, only with https://', f'{len(hosts)} open service{"s" * (len(hosts) > 1)} answer{"s" * (len(hosts) == 1)} from outside'))
    return results


@check('Configuration')
def configuration_check(ctx):
    from setup_config import FORMAT_VERSION
    found = ctx.config.get('meta', {}).get('format_version')
    if found == FORMAT_VERSION:
        return Result('Configuration', 'format', PASS, f'format version {found} matches this release', 'match this version', lines=(f'format {found}, matches this version',))
    return Result('Configuration', 'format', FAIL,
                  f'format version {found or "missing"}, this release uses {FORMAT_VERSION}. '
                  'Remove the installation with bash install.sh uninstall and install again.')


@check('Network')
def network_check(ctx):
    """The address saved in the settings is the one this server has now (a router that changed it breaks every device)."""
    code, out = ctx.run(['ip', '-4', '-o', 'addr', 'show'])
    if code != 0:
        return Result('Network', 'server address', SKIPPED, 'the addresses of this server could not be listed')
    wanted = ctx.host_ip + '/'
    how = 'reserved in your router' if ctx.config.get('network', {}).get('stable_ip') == 'router' else 'set on this server'
    if any(wanted in part for part in out.split()):
        return Result('Network', 'server address', PASS, f'{ctx.host_ip} is configured on this server ({how})', ctx.host_ip, lines=(ctx.host_ip, how))
    return Result('Network', 'server address', FAIL,
                  f'{ctx.host_ip} is not an address of this server now. Check the reservation in your router, '
                  'then run: mlsk repair dns')


@check('Notifications')
def notification_check(ctx):
    """Only with --notify: one test message of every level through every selected channel (6.3).

    The four levels look and sound different on the phone (ntfy priority 2 to 5, Telegram silent or with sound),
    so one message of each shows that all of them arrive.
    """
    if not getattr(ctx, 'notify_enabled', False):
        return Result('Notifications', 'test message', SKIPPED, 'run with --notify to send one of each level', 'sudo mlsk selftest --notify', lines=('Send a test: sudo mlsk selftest --notify',))
    if ctx.send is None:
        return Result('Notifications', 'test message', SKIPPED, 'no sender is available')
    results = []
    for notifier in channels.chosen(ctx.channel):
        channel = notifier.ID
        for level in TEST_LEVELS:
            name = f'{channel} {level}'
            title, body = f'melSanKel selftest: {level}', f'Test message of level {level}. No action needed.'
            sent = ctx.send(level, title, body, channel).get(channel)
            again = False
            if sent not in ('SENT', 'MUTED'):
                # One more try after a short pause: a chat service can answer late once (the alerts never repeat like this).
                ctx.sleep(3)
                sent = ctx.send(level, title, body, channel).get(channel)
                again = sent == 'SENT'
            if sent == 'SENT':
                results.append(Result('Notifications', name, PASS,
                                      'sent on the second try (the first answer was late)' if again else 'sent', level,
                                      lines=(level + (' sent on the second try' if again else ' sent'),)))
            elif sent == 'MUTED':
                results.append(Result('Notifications', name, SKIPPED, 'held back by /mute in the Telegram bot (send /mute_off)'))
            else:
                results.append(Result('Notifications', name, FAIL, 'the message was not delivered after two tries.' + getattr(notifier, 'FAILED_HINT', '')))
                break  # the other levels would fail the same way; do not send more into a broken channel
    return results or Result('Notifications', 'test message', SKIPPED, 'no channel is selected')


# ---------------------------------------------------------------------------

def run_checks(ctx, notify=False):
    """Run every registered check; a check that crashes is reported as FAIL."""
    ctx.notify_enabled = notify
    results = []
    for area, function in CHECKS:
        try:
            outcome = function(ctx)
        except Exception as exc:  # one broken check must not hide the others
            outcome = Result(area, function.__name__, FAIL, f'check crashed: {exc.__class__.__name__}')
        results.extend(outcome if isinstance(outcome, list) else [outcome])
    return results


def summary(results):
    """`35 passed, 1 warning, 0 failed.`; the warnings are named only when there are any."""
    count = {status: sum(1 for item in results if item.status == status) for status in (PASS, WARNING, FAIL)}
    warnings = f", {count[WARNING]} warning{'' if count[WARNING] == 1 else 's'}" if count[WARNING] else ''
    return f'{count[PASS]} passed{warnings}, {count[FAIL]} failed.'


def render_plain(results):
    """The result as plain text (also used by the report)."""
    width = max([len(item.area) for item in results] + [4])
    lines = []
    for item in results:
        lines.append(f'{SHOWN.get(item.status, item.status):7}  {item.area:<{width}}  {item.name}: {item.detail}'.rstrip())
    lines.append(summary(results))
    return '\n'.join(lines)


def _label(item):
    """The name of the row of one result in the short form."""
    for _, areas in GROUPS:
        if item.area in areas:
            if areas[item.area]:
                return areas[item.area]
            name = {'timers': 'schedule'}.get(item.name, item.name)
            if item.area == 'Applications':  # `Notes containers`, `Notes DNS` and `Notes HTTPS` are one application
                name = {'your applications': 'Applications'}.get(name, re.sub(r' (containers|DNS|HTTPS)$', '', name))
            if item.area == 'Notifications':  # `ntfy info`, `ntfy warning` are one channel
                name = 'Notifications' if name == 'test message' else name.split(' ')[0]
            return name if name[:1].isupper() or name == 'ntfy' else name[:1].upper() + name[1:]
    return item.area


def _row(item):
    """The name of the row of one result with `--all`."""
    if item.area == 'HTTPS':
        return item.name
    return ROWS_ALL.get(item.name, item.name) if item.area in ('NPM', 'Tailscale', 'Cloudflare') else _label(item)


def _text(items, wrong):
    """One text for the results of one row. When a part of the area is wrong, only the names of the good parts are said."""
    if items[0].area == 'HTTPS':
        return f'{"" if any(item.area == "HTTPS" for item in wrong) else "all "}{len(items)} services answer'
    if items[0].area != 'Host' and any(item.area == items[0].area and _label(item) == _label(items[0]) for item in wrong):
        return ', '.join(item.name for item in items)
    return ', '.join(dict.fromkeys(item.short or item.detail for item in items))


def _sections(results, wrong, everything):
    """[(title, [(checked, name, lines)])]: what is in order by subject, then what was not checked."""
    groups = [(title, tuple(areas)) for title, areas in GROUPS]
    if everything:
        own = {area for _, areas in GROUPS_ALL for area in areas}
        groups = [*GROUPS_ALL, *((title, areas) for title, areas in groups if not own & set(areas))]
    known = {area for _, areas in groups for area in areas}
    groups.append(('Other', tuple(dict.fromkeys(item.area for item in results if item.area not in known))))
    name = _row if everything else _label
    sections = []
    for title, areas in groups:
        rows = {}
        for area in areas:
            # The two answers to an unknown name belong together.
            for item in sorted((item for item in results if item.area == area), key=lambda item: area == 'NPM' and not item.name.startswith('unknown')):
                if item.status == PASS:
                    rows.setdefault(name(item), []).append(item)
        if rows:
            sections.append((title, [(True, label, [line for item in items for line in item.lines or (item.detail,)] if everything else [_text(items, wrong)])
                                     for label, items in rows.items()]))
    skipped = {}
    for item in results:
        if item.status == SKIPPED:
            skipped.setdefault((_label(item), item.lines or (item.detail,) if everything else (item.short or item.detail,)))
    if skipped:
        sections.append(('Not checked', [(False, label, lines) for label, lines in skipped]))
    return sections


def show(results, everything=False):
    """What is wrong first, then the areas by subject, and at the end what was not checked. `everything`: a row for every check."""
    from terminal_format import blank_line, check_rows, color, columns, output, status, symbol
    wrong = [item for item in results if item.status in (FAIL, WARNING)]
    for item in wrong:
        label = _label(item)
        if item.lines and (item.area, item.name) == ('Host', 'checks'):  # several things, one below the other
            kind = 'error' if item.status == FAIL else 'warning'
            columns([(color(symbol(kind), 'red' if kind == 'error' else 'yellow') + ' ' + label, item.lines[0]), *((' ', line) for line in item.lines[1:])])
            continue
        status('', label + ('' if item.name.lower() == label.lower() else ', ' + item.name) + ': ' + item.detail, 'error' if item.status == FAIL else 'warning')
    check_rows(_sections(results, wrong, everything))
    blank_line()
    output('  ' + summary(results))
    if not everything:
        output('  Details: sudo mlsk selftest --all')


def main(argv=None):
    from terminal_format import Progress, error, heading
    given = argv if argv is not None else sys.argv[1:]
    notify = '--notify' in given
    import backup_manager
    try:
        with backup_manager.operation_lock(checks=True):
            ctx = Context.live()
            with Progress('Checking') as progress:
                results = run_checks(ctx, notify=notify)
                progress.clear()
    except RuntimeError as exc:
        error(str(exc) + ' Run the selftest again when it has finished.')
        return 1
    heading('SELFTEST')
    show(results, '--all' in given)
    return 1 if any(item.status == FAIL for item in results) else 0


if __name__ == '__main__':
    sys.exit(main())
