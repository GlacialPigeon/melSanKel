"""Beszel: automatic setup without a hand-made account (36, B2, B3, B5).

The hub creates its first user from `USER_EMAIL` and `USER_PASSWORD` in its environment. This module signs in with
that user through the PocketBase API of the hub, reads the public key of the hub (the agent needs it as KEY),
adds the system of this server (the Unix socket of the agent) once and reports whether the hub can see the agent.
Nothing here is guessed: the routes and fields were read from the Beszel source, and every failure names what
failed. The password is never shown."""
from __future__ import annotations
import json
import time
import urllib.error
import urllib.parse
import urllib.request

PORT = 8090
SOCKET = '/beszel_socket/beszel.sock'
AGENT_PORT = '45876'
MONITOR_SECONDS = 60
INTERNET = '9.9.9.9'  # the server that Pi-hole asks by default: a number, so that the check does not need Pi-hole


class BeszelError(RuntimeError):
    """A readable reason; the text never contains the password or the token."""


def request(address, method, path, data=None, token=None, opener=None):
    """One JSON request to the hub (plain HTTP over the Docker network, no proxy)."""
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = token
    body = json.dumps(data).encode() if data is not None else None
    call = urllib.request.Request('http://' + address + path, data=body, headers=headers, method=method)
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(call, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise BeszelError('Beszel answered HTTP ' + str(exc.code) + ' for ' + method + ' ' + path.split('?')[0] + '.') from None
    except (OSError, urllib.error.URLError, ValueError) as exc:
        raise BeszelError('Beszel could not be reached (' + type(exc).__name__ + ').') from None


def login(address, email, password, opener=None):
    """(token, user id) of the first user."""
    try:
        answer = request(address, 'POST', '/api/collections/users/auth-with-password',
                         {'identity': email, 'password': password}, opener=opener)
    except BeszelError as error:
        if 'HTTP 400' in str(error):
            raise BeszelError('Beszel did not accept the login saved in beszel/.env (USER_EMAIL and USER_PASSWORD only work '
                              'when the hub is created; after that the account lives in the hub).') from None
        raise
    try:
        return answer['token'], answer['record']['id']
    except (KeyError, TypeError):
        raise BeszelError('Beszel gave an unexpected answer to the login.') from None


def change_password(address, email, password, new, opener=None):
    """The user, and the administrator of the database behind it, which Beszel makes with the same login. Only that one may change a
    password. Every open session ends."""
    try:
        root = request(address, 'POST', '/api/collections/_superusers/auth-with-password', {'identity': email, 'password': password}, opener=opener)
    except BeszelError as error:
        if 'HTTP 400' in str(error):
            raise BeszelError('Its administrator of the database (/_/) has another password. Change the password on its page') from None
        raise
    user = login(address, email, password, opener)[1]

    def put(collection, identifier, value, old):
        request(address, 'PATCH', f'/api/collections/{collection}/records/{urllib.parse.quote(identifier)}', {'oldPassword': old, 'password': value, 'passwordConfirm': value},
                token=root['token'], opener=opener)
    put('users', user, new, password)
    try:
        put('_superusers', root['record']['id'], new, password)
    except BeszelError:
        put('users', user, password, new)  # both or none
        raise


def public_key(address, token, opener=None):
    """The public SSH key of the hub; the agent accepts only this key."""
    key = request(address, 'GET', '/api/beszel/info', token=token, opener=opener).get('key', '')
    if not key.startswith('ssh-'):
        raise BeszelError('Beszel did not give its public key.')
    return key


def find_system(address, token, host=SOCKET, opener=None):
    """The record of the system with this host, or None."""
    query = urllib.parse.urlencode({'filter': "host='" + host + "'", 'perPage': '1', 'fields': 'id,name,host,status'})
    items = request(address, 'GET', '/api/collections/systems/records?' + query, token=token, opener=opener).get('items', [])
    return items[0] if items else None


def ensure_system(address, token, user_id, name, host=SOCKET, opener=None):
    """(record, created). Adds the system once; a system that exists (also one that was renamed) is left alone."""
    found = find_system(address, token, host, opener)
    if found:
        return found, False
    created = request(address, 'POST', '/api/collections/systems/records',
                      {'name': name, 'host': host, 'port': AGENT_PORT, 'users': [user_id]}, token=token, opener=opener)
    if not created.get('id'):
        raise BeszelError('Beszel did not create the system.')
    return created, True


def system_name(network, host):
    """`server (192.168.1.13)`: what tells this server from another one. Its connection is a socket, so Beszel shows no address."""
    return host + ' (' + network['host_ip'] + ')'


def ensure_monitors(address, token, system_id, targets, opener=None):
    """Beszel pings `targets` ({name: address}) from this server: is the router there, is the internet there. Each is added once.
    Beszel up to 0.21 has no names and shows the address; it ignores the field. A name is filled in when a newer one has none."""
    collection = '/api/collections/network_monitors/records'
    query = urllib.parse.urlencode({'filter': "system='" + system_id + "'", 'perPage': '200'})
    found = {item.get('target'): item for item in
             request(address, 'GET', collection + '?' + query, token=token, opener=opener).get('items', [])}
    added = []
    for name, target in targets.items():
        if target not in found:
            request(address, 'POST', collection, {'system': system_id, 'name': name, 'target': target, 'protocol': 'icmp',
                                                  'port': 0, 'interval': MONITOR_SECONDS, 'enabled': True}, token=token, opener=opener)
            added.append(name)
        elif found[target].get('name') == '':
            request(address, 'PATCH', collection + '/' + urllib.parse.quote(found[target]['id']), {'name': name}, token=token, opener=opener)
    return added


def status(address, token, system_id, opener=None):
    """up, down, pending or paused."""
    record = request(address, 'GET', '/api/collections/systems/records/' + urllib.parse.quote(system_id), token=token, opener=opener)
    return record.get('status', '')


def wait_up(address, token, system_id, timeout=120, interval=5, opener=None, sleep=time.sleep, clock=time.monotonic):
    """The status when it is `up`, else the last status after the timeout."""
    deadline = clock() + timeout
    last = ''
    while True:
        last = status(address, token, system_id, opener)
        if last == 'up' or clock() >= deadline:
            return last
        sleep(interval)


def prepare(address, email, password, name, opener=None):
    """Sign in, read the key and add the system. Returns the key, the token, the system record and whether it was created."""
    token, user_id = login(address, email, password, opener)
    key = public_key(address, token, opener)
    record, created = ensure_system(address, token, user_id, name, opener=opener)
    return {'key': key, 'token': token, 'system': record, 'created': created}
