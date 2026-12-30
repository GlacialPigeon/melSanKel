"""Vaultwarden: the admin page and the temporary registration window (11.4, 20.4, 29.4, V5, C8).

The admin token is shown once and only its Argon2id hash is saved. The hash is made by Vaultwarden itself
(`vaultwarden hash` inside its container): that is the program that later checks it. The command asks for the
password on the terminal, so it is run in a pseudo terminal; the password goes in through that terminal and is
never written to a file or shown.

The admin page is on for a limited time too (an hour when nothing else is said), so its token does not have to be kept. `_lab/vault-admin.json`
holds the end time. It ends like the registration: by a timer of its own, or by the periodic check when that one was lost.

The registration window is a number of minutes. `_lab/vault-signups.json` keeps the end time, a one-time timer
closes the window at that time, and the periodic check closes it when the timer was lost (a restart of the server)."""
from __future__ import annotations
import http.cookiejar
import json
import os
import re
import secrets
import select
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WINDOW = '_lab/vault-signups.json'
ADMIN_WINDOW = '_lab/vault-admin.json'
DEFAULT_MINUTES = 15
ADMIN_MINUTES = 60
MAXIMUM_MINUTES = 240
TIMER = 'melsankel-vault-signups-close'
ADMIN_TIMER = 'melsankel-vault-admin-off'
HASH_PATTERN = re.compile(r"ADMIN_TOKEN='(\$argon2[A-Za-z0-9$=,+/._-]+)'")


class VaultError(RuntimeError):
    """A readable reason; it never contains the token or the password."""


def new_token():
    return secrets.token_urlsafe(24)


def phc_hash(argv, password, timeout=120):
    """The Argon2id hash of `password` made by `vaultwarden hash`, which reads the password twice from a terminal."""
    import pty
    import signal
    pid, descriptor = pty.fork()
    if pid == 0:  # the child: becomes the command, with the pseudo terminal as its terminal
        try:
            os.execvp(argv[0], argv)
        finally:
            os._exit(127)
    seen = b''
    sent = 0
    deadline = time.monotonic() + timeout
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise VaultError('Vaultwarden did not make the hash in time.')
            ready, _, _ = select.select([descriptor], [], [], min(remaining, 1.0))
            if not ready:
                continue
            try:
                chunk = os.read(descriptor, 4096)
            except OSError:  # the child closed its terminal: the output is complete
                break
            if not chunk:
                break
            seen += chunk
            # the prompts are "Password: " and "Confirm Password: "; both end in "Password: "
            while sent < 2 and seen.count(b'Password: ') > sent:
                os.write(descriptor, password.encode() + b'\n')
                sent += 1
    finally:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
    found = HASH_PATTERN.search(seen.decode(errors='replace'))
    if not found:
        raise VaultError('Vaultwarden did not return a hash.')
    return found.group(1)


def minutes_from(value, default=DEFAULT_MINUTES):
    """The number of minutes of the window; None means the default. Raises VaultError for an unusable value."""
    if value is None:
        return default
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        raise VaultError('The time must be a whole number of minutes, for example 30.') from None
    if not 1 <= minutes <= MAXIMUM_MINUTES:
        raise VaultError('The time must be between 1 and ' + str(MAXIMUM_MINUTES) + ' minutes.')
    return minutes


def clock(until):
    return time.strftime('%H:%M', time.localtime(until))


def spoken_window(until, minutes):
    """`until 17:25 (5 minutes)`"""
    number, unit = (minutes // 60, 'hour') if minutes % 60 == 0 else (minutes, 'minute')
    return f"until {clock(until)} ({number} {unit}{'' if number == 1 else 's'})"


def write_window(root, minutes, now=None, window=WINDOW):
    now = time.time() if now is None else now
    path = Path(root) / window
    path.write_text(json.dumps({'opened': int(now), 'until': int(now + minutes * 60)}) + '\n')
    path.chmod(0o644)
    return int(now + minutes * 60)


def read_window(root, window=WINDOW):
    """The end time (epoch seconds) of the open window, or None."""
    try:
        return int(json.loads((Path(root) / window).read_text())['until'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def clear_window(root, window=WINDOW):
    try:
        (Path(root) / window).unlink(missing_ok=True)
    except PermissionError:  # closed by a user who cannot change the file: the periodic check removes it later
        pass


def expired(root, now=None, window=WINDOW):
    """True when a window was opened and its time is over."""
    until = read_window(root, window)
    return until is not None and (time.time() if now is None else now) >= until


class Page:
    """The admin page of a running Vaultwarden, signed in. Only there can the account of somebody else be locked or deleted (B39)."""

    def __init__(self, server, token, opener=None):
        import certificates
        self.server = server + '/admin'
        self.opener = opener or urllib.request.build_opener(urllib.request.HTTPSHandler(context=certificates.context()),
                                                            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())).open
        self._call('', urllib.parse.urlencode({'token': token}).encode(), 'application/x-www-form-urlencoded')

    def _call(self, path, data=None, kind='application/json'):
        request = urllib.request.Request(self.server + path, data=data, headers={'Content-Type': kind, 'Accept': 'application/json'} if data is not None else {})
        try:
            with self.opener(request, timeout=60) as answer:
                return answer.read()
        except urllib.error.HTTPError as error:
            raise VaultError(f'Vaultwarden did not accept it: HTTP {error.code}') from None
        except OSError:
            raise VaultError('Vaultwarden does not answer') from None

    def account(self, *who):
        """{'id', 'email'} of the account with one of these ids or addresses, the first that is found, or None."""
        users = json.loads(self._call('/users'))
        return next((user for name in who if name for user in users if name.casefold() in (user['id'].casefold(), user['email'].casefold())), None)

    def lock(self, account):
        """All devices are signed out and nobody can sign in. What is in the vault stays."""
        self._call(f"/users/{account['id']}/disable", b'{}')

    def unlock(self, account):
        self._call(f"/users/{account['id']}/enable", b'{}')

    def delete(self, account):
        self._call(f"/users/{account['id']}/delete", b'{}')
