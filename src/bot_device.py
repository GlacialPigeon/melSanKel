"""What the reading commands of the bot fetch from the device, in small pieces that can be tested without it (5.1).

`cli/telegram.py` (BotSystem) calls these with the real device; the tests call them with fakes.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager

import backup_estimate
import redact
import service_log

LOG_LIMIT = 12000  # characters of a log that go to the chat; the end of the log is the interesting part
ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')


def trim_logs(text: str, limit: int = LOG_LIMIT) -> tuple[str, bool]:
    """The log without colours and without secrets, cut to its last `limit` characters at a line end. (text, was_cut)."""
    clean = redact.redact_secrets(ANSI.sub('', text or '')).strip()
    if len(clean) <= limit:
        return clean, False
    tail = clean[-limit:]
    return tail[tail.find('\n') + 1:] if '\n' in tail else tail, True


LOG_LINES = 20
_LOGFMT = re.compile(r'time="(?P<day>\d{4}[-/]\d\d[-/]\d\d)[ T](?P<minute>\d\d:\d\d)[^"]*" level=(?P<level>\w+) msg="(?P<text>(?:[^"\\]|\\.)*)"(?P<rest>.*)$')


def recent_lines(text: str, today: str, count: int = LOG_LINES) -> str:
    """The newest lines of `docker compose logs --timestamps`, in order of time over all containers of the service. The name of the
    container stands before a line only when there are several; `time=... level=... msg=...` is written as `19:21 text`."""
    found = []
    for line in ANSI.sub('', text or '').splitlines():
        match = service_log.LINE.match(line)
        moment = match['time'] if match and match['time'] else found[-1][0] if found else ''
        found.append((moment, match['container'].removeprefix('mlsk-') if match else '', match['text'] if match else line))
    several = len({container for _, container, _ in found if container}) > 1
    lines = []
    for _, container, line in sorted((item for item in found if item[2].strip()), key=lambda item: item[0])[-count:]:
        match = _LOGFMT.match(line)
        if match:
            day = match['day'].replace('/', '-')
            line = ('' if day == today else day + ' ') + match['minute'] + ' ' + ('' if match['level'] == 'info' else match['level'] + ': ') + match['text'].replace('\\"', '"') + match['rest']
        lines.append((f'{container}: ' if several and container else '') + line)
    return '\n'.join(lines)


def backup_sizes(record: dict) -> list[tuple[str, int, int]]:
    """[(who, bytes, seconds away)] of the last backup, the core first. Empty before the first backup of this kind."""
    return [(backup_estimate.label(group), group['size'], group.get('stopped_s', 0))
            for group in record.get('groups') or [] if isinstance(group.get('size'), int)]


def net_facts(host) -> dict:
    """The address of the server, its name and Tailscale. Every part is optional: a missing one is just left out."""
    facts = {'ip': host.server_ip() or '', 'domain': host.domain() or '', 'tailscale': '', 'tailscale_ips': []}
    if not host.uses('tailscale'):
        return facts
    facts['tailscale'] = 'not installed'
    code, out = host.run(['tailscale', 'status', '--json'])
    if code != 127:
        try:
            data = json.loads(out)
            facts['tailscale'] = str(data.get('BackendState') or 'not answering')
            facts['tailscale_ips'] = [ip for ip in (data.get('Self') or {}).get('TailscaleIPs', []) if '.' in ip]
        except (ValueError, AttributeError):
            facts['tailscale'] = 'not answering'
    return facts


class PiholeError(RuntimeError):
    """A readable reason why the statistics could not be read."""


def _call(address, method, path, headers=None, data=None, opener=None):
    request = urllib.request.Request('http://' + address + path, data=data, method=method, headers=headers or {})
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=15) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        raise PiholeError('Pi-hole answered with HTTP ' + str(error.code) + '.') from None
    except (OSError, urllib.error.URLError) as error:
        raise PiholeError('Pi-hole could not be reached (' + type(error).__name__ + ').') from None
    try:
        return json.loads(body) if body else {}
    except ValueError:
        raise PiholeError('Pi-hole gave an unexpected answer.') from None


@contextmanager
def _pihole(address, password, opener=None):
    """`call(method, path, data)` for the API of Pi-hole (version 6), signed in. The session ends afterwards: Pi-hole has only a few."""
    if not address:
        raise PiholeError('Pi-hole is not running.')
    as_json = {'Content-Type': 'application/json'}
    login = _call(address, 'POST', '/api/auth', as_json, json.dumps({'password': password}).encode(), opener)
    sid = (login.get('session') or {}).get('sid')
    if not sid:
        raise PiholeError('Pi-hole did not accept the saved password.')
    try:
        yield lambda method, path, data=None: _call(address, method, path, {'sid': sid, **(as_json if data is not None else {})},
                                                    None if data is None else json.dumps(data).encode(), opener)
    finally:
        try:
            _call(address, 'DELETE', '/api/auth', {'sid': sid}, None, opener)
        except PiholeError:
            pass  # the session ends by itself


def pihole_stats(address: str, password: str, opener=None) -> dict:
    """Queries today: total, blocked, percent, clients, domains on the blocklists."""
    with _pihole(address, password, opener) as call:
        data = call('GET', '/api/stats/summary')
    queries, clients, gravity = data.get('queries') or {}, data.get('clients') or {}, data.get('gravity') or {}
    try:
        return {'total': int(queries['total']), 'blocked': int(queries['blocked']), 'percent': float(queries.get('percent_blocked', 0)),
                'clients': int(clients.get('active', 0)), 'blocklist': int(gravity.get('domains_being_blocked', 0))}
    except (KeyError, TypeError, ValueError):
        raise PiholeError('Pi-hole gave an unexpected answer.') from None


def pihole_blocking(address: str, password: str, opener=None, change=None) -> dict:
    """{'on': bool, 'left': seconds until it changes by itself, or None}. `change`: (on, seconds or None) is set first."""
    with _pihole(address, password, opener) as call:
        data = call('GET', '/api/dns/blocking') if change is None else call('POST', '/api/dns/blocking', {'blocking': change[0], 'timer': change[1]})
    if data.get('blocking') not in ('enabled', 'disabled'):
        raise PiholeError('Pi-hole gave an unexpected answer.')
    left = data.get('timer')
    return {'on': data['blocking'] == 'enabled', 'left': float(left) if isinstance(left, (int, float)) else None}


def pihole_blocked(address: str, password: str, opener=None) -> list[str]:
    """The names that were blocked last, each once, the newest first."""
    with _pihole(address, password, opener) as call:
        found = call('GET', '/api/stats/recent_blocked?count=200').get('blocked') or []
    return list(dict.fromkeys(str(name) for name in found if name and name != 'hidden'))


def pihole_allow(address: str, password: str, domain: str, opener=None) -> bool:
    """Put one name on the list of allowed ones. False when it was there already."""
    path = '/api/domains/allow/exact'
    with _pihole(address, password, opener) as call:
        if any(row.get('domain') == domain and row.get('enabled') for row in call('GET', path).get('domains') or []):
            return False
        call('PUT', path + '/' + urllib.parse.quote(domain), {'type': 'allow', 'kind': 'exact', 'comment': 'Allowed in Telegram', 'enabled': True})
    return True
