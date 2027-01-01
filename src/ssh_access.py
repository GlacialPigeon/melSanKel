"""Safe SSH (`mlsk ssh`, B45): who may sign in to the server, with a key each. It has nothing to do with the list of people.

Everything here runs as root and asks nothing; the questions are in cli/ssh.py. The settings of SSH are one file of our own, which is read
before all others. It is on trial first: a timer deletes it again when nobody confirms that the sign-in works. The list belongs to this
server and not to the services, so it is no part of a backup."""
from __future__ import annotations

import base64
import binascii
import grp
import hashlib
import json
import os
import pwd
import re
import secrets
import struct
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

import change_journal

CONFIG = Path('/etc/ssh/sshd_config.d/00-melsankel.conf')
STATE = change_journal.STATE / 'ssh.json'
SEEN = 'ssh-seen.json'  # beside it, written by the checks of the server too, so it can never undo a change of the list
GROUP = 'mlsk-ssh'
SSHD = '/usr/sbin/sshd'
ADMIN = 'admin'       # the only kind now; another one can later be allowed only some commands
GROUPS = ('sudo', 'docker')
TRIAL = 300           # seconds until the old settings are back
TIMER = 'melsankel-ssh-back'
NOLOGIN = ('nologin', 'false', 'sync')
SETTINGS = {'permitrootlogin': 'no', 'passwordauthentication': 'no', 'kbdinteractiveauthentication': 'no', 'pubkeyauthentication': 'yes',
            'authenticationmethods': 'publickey', 'allowgroups': GROUP}
TEXT = f"""\
# Made by melSanKel: mlsk ssh setup
# Only the people in `mlsk ssh` can sign in, and only with a key.
PermitRootLogin no
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
AllowGroups {GROUP}
"""
KINDS = ('ssh-ed25519', 'ssh-rsa', 'ecdsa-sha2-nistp256', 'ecdsa-sha2-nistp384', 'ecdsa-sha2-nistp521', 'sk-ssh-ed25519@openssh.com', 'sk-ecdsa-sha2-nistp256@openssh.com')
SHORTEST_RSA = 2048


class Refused(RuntimeError):
    """Something that the person can put right, in one sentence."""


def _run(*command, text=None, check=True) -> str:
    try:
        done = subprocess.run([str(part) for part in command], input=text, capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'{command[0]}: no answer for a minute') from None
    if check and done.returncode:
        raise RuntimeError(f'{command[0]}: ' + ((done.stderr or done.stdout).strip().splitlines() or ['failed'])[-1])
    return done.stdout


# --- keys --------------------------------------------------------------------------------------------------------------------------------------

def _parts(blob: bytes) -> list[bytes]:
    found = []
    while blob:
        size = struct.unpack('>I', blob[:4])[0]
        if len(blob) < 4 + size:
            raise ValueError
        found.append(blob[4:4 + size])
        blob = blob[4 + size:]
    return found


def read_key(line: str) -> dict:
    """{kind, line, fingerprint} of a public key. Raises Refused with what is wrong."""
    line = line.strip()
    if 'PRIVATE KEY' in line:
        raise Refused('This is the private key. It must never leave your computer. Make a new one, and paste the file that ends with .pub')
    words = line.split(None, 2)
    if len(words) < 2 or words[0] not in KINDS:
        raise Refused('This is not a public key. It is one line and starts with ssh-ed25519')
    try:
        blob = base64.b64decode(words[1], validate=True)
        parts = _parts(blob)
        right = parts[0].decode() == words[0] and len(parts) > 1
    except (binascii.Error, ValueError, struct.error, IndexError):
        right = False
    if not right:
        raise Refused('The key is not whole. Copy the whole line')
    if words[0] == 'ssh-rsa' and int.from_bytes(parts[2] if len(parts) > 2 else b'', 'big').bit_length() < SHORTEST_RSA:
        raise Refused('This key is too short to be safe. Make a new one')
    comment = ''.join(letter for letter in (words[2] if len(words) > 2 else '') if letter.isprintable())
    return {'kind': words[0], 'line': ' '.join(filter(None, (words[0], words[1], comment))), 'comment': comment,
            'fingerprint': 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')}


def _key_file(account: str) -> str:
    return pwd.getpwnam(account).pw_dir + '/.ssh/authorized_keys'


def _as(account: str, script: str, *values, text=None) -> str:
    """As the person, in the home folder of the person: a link there cannot lead root to another file."""
    return _run('runuser', '-u', account, '--', 'sh', '-c', script, 'sh', *values, text=text)


def _lines(account: str) -> list[str]:
    return _as(account, 'if [ -f "$1" ]; then cat "$1"; fi', _key_file(account)).splitlines()


def keys(account: str) -> list[dict]:
    """The keys that open this account. Lines with options are kept, they are only not shown."""
    found = []
    for line in _lines(account):
        try:
            found.append(read_key(line))
        except Refused:
            continue
    return found


def _write_keys(account: str, lines: list[str]) -> None:
    _as(account, 'set -e; umask 077; mkdir -p "$(dirname "$1")"; cat > "$1.new"; mv "$1.new" "$1"', _key_file(account),
        text=''.join(line + '\n' for line in lines))


def add_key(account: str, key: dict) -> bool:
    """False when the account has it already."""
    if key['fingerprint'] in {one['fingerprint'] for one in keys(account)}:
        return False
    _write_keys(account, [*_lines(account), key['line']])
    return True


def key_owner(key: dict, state: dict) -> str | None:
    """Who uses this key already. Everybody has one of his own, so one can be taken away without the others."""
    for user in state['users']:
        if exists(user['account']) and key['fingerprint'] in {one['fingerprint'] for one in keys(user['account'])}:
            return user['name']
    return None


# --- the list ----------------------------------------------------------------------------------------------------------------------------------

def load() -> dict:
    """{version, users: [{id, name, account, type, made}], closed: [the same], trial: when the old settings come back or None}"""
    try:
        state = json.loads(STATE.read_text(encoding='utf-8'))
    except FileNotFoundError:
        state = {}
    return {'version': 1, 'users': [], 'closed': [], 'trial': None, **state}


def save(state: dict) -> None:
    _write(STATE, state)


def _write(file: Path, data: dict) -> None:
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.ssh-', dir=file.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, file)
    finally:
        Path(temporary).unlink(missing_ok=True)


def exists(account: str) -> bool:
    try:
        pwd.getpwnam(account)
    except KeyError:
        return False
    return True


def account_name(name: str) -> str:
    """`Žiga Čuček` is `ziga-cucek`."""
    plain = unicodedata.normalize('NFKD', name.translate(str.maketrans('đĐłŁøØß', 'dDlLoOs'))).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'^[^a-z]+', '', '-'.join(re.findall(r'[a-z0-9_]+', plain)))[:30].rstrip('-')


def find(state: dict, name: str) -> dict | None:
    wanted = name.strip().casefold()
    return next((user for user in state['users'] if wanted in (user['name'].casefold(), user['account'])), None)


def _entry(state: dict, name: str, account: str, made: bool) -> dict:
    """Somebody who comes back keeps the id."""
    before = next((user for user in state['closed'] if user['account'] == account), None)
    state['closed'] = [user for user in state['closed'] if user is not before]
    user = {'id': before['id'] if before else 's-' + secrets.token_hex(4), 'name': name, 'account': account, 'type': ADMIN, 'made': before['made'] if before else made}
    state['users'].append(user)
    return user


def _join(account: str, group: str) -> bool:
    """True when the account was not in the group before."""
    found = grp.getgrnam(group)
    if account in found.gr_mem or pwd.getpwnam(account).pw_gid == found.gr_gid:
        return False
    _run('gpasswd', '-a', account, group)
    return True


def _group() -> None:
    _run('groupadd', '--force', '--system', GROUP)


def _shut(account: str) -> bool:
    """An account that `remove_user` closed. It outlives an installation, the list does not (finding 124)."""
    fields = _run('getent', 'shadow', account, check=False).strip().split(':')
    return len(fields) > 7 and fields[7] == '1' and pwd.getpwnam(account).pw_shell.endswith('/nologin')


def add_user(name: str, key: dict) -> tuple[dict, str | None]:
    """(the new user, the first password for sudo). No password for an account that was here before melSanKel: it has one."""
    state, account = load(), account_name(name)
    if not account:
        raise Refused('The name needs at least one letter')
    there = exists(account)
    closed = there and (any(user['account'] == account for user in state['closed']) or _shut(account))
    if there and not 1000 <= pwd.getpwnam(account).pw_uid < 60000:
        raise Refused(f'The name {account} belongs to the system. Choose another one')
    password = None
    _group()
    if not there:
        _run('useradd', '--create-home', '--shell', '/bin/bash', '--comment', re.sub(r'[:,\n]', ' ', name), account)
    elif closed:
        _run('usermod', '--expiredate', '', '--shell', '/bin/bash', account)
    try:
        if not there or closed:
            password = '-'.join(secrets.token_hex(2) for _ in range(4))
            _run('chpasswd', text=f'{account}:{password}\n')
            _run('chage', '-d', '0', account)
        for group in GROUPS:
            _join(account, group)
        add_key(account, key)
        _join(account, GROUP)  # the last one, it opens the door
        user = _entry(state, name, account, not there or closed)
        save(state)
    except BaseException:
        if not there:
            _run('userdel', '--remove', account, check=False)
        raise
    return user, password


def first_user(account: str) -> dict:
    """The one who turns it on."""
    state = load()
    _group()
    _join(account, GROUP)
    user = find(state, account) or _entry(state, account, account, False)
    save(state)
    return user


def remove_key(user: dict, fingerprint: str) -> None:
    def other(line):
        try:
            return read_key(line)['fingerprint'] != fingerprint
        except Refused:
            return True
    _write_keys(user['account'], [line for line in _lines(user['account']) if other(line)])


def remove_user(user: dict, keep_working: bool) -> None:
    """Nobody can sign in with this account any more, and its open sessions end. The files stay.

    `keep_working`: it is the account of the installation. melSanKel still runs commands with it, so it only loses every way to sign in."""
    state, account = load(), user['account']
    if exists(account):
        _run('gpasswd', '-d', account, GROUP, check=False)
        _write_keys(account, [])
        _run('usermod', '--lock', account)
        if not keep_working:
            _run('usermod', '--expiredate', '1', '--shell', '/usr/sbin/nologin', account)
            for group in GROUPS:
                _run('gpasswd', '-d', account, group, check=False)
            _run('loginctl', 'disable-linger', account, check=False)
            _end_everything(account)
        else:
            _end_sessions(account)
    state['users'] = [one for one in state['users'] if one['id'] != user['id']]
    state['closed'].append(user)
    save(state)


def _end_everything(account: str) -> None:
    """The system ends the sessions. Only what is still there afterwards is stopped hard: that would also hit the manager of the
    sessions, and the system then counts it as a failed service."""
    unit = f'user@{pwd.getpwnam(account).pw_uid}.service'
    _run('loginctl', 'terminate-user', account, check=False)
    for _ in range(20):
        if not _run('pgrep', '-u', account, check=False).strip():
            break
        time.sleep(0.5)
    else:
        _run('pkill', '-KILL', '-u', account, check=False)
        time.sleep(1)
    _run('systemctl', 'reset-failed', unit, check=False)


def _end_sessions(account: str) -> None:
    for line in _run('loginctl', 'list-sessions', '--no-legend', check=False).splitlines():
        words = line.split()
        if len(words) > 2 and words[2] == account:
            _run('loginctl', 'kill-session', '--signal=KILL', words[0], check=False)


# --- the settings of SSH -----------------------------------------------------------------------------------------------------------------------

def is_on() -> bool:
    return CONFIG.is_file()


def installed() -> bool:
    return Path(SSHD).is_file()


def effective(account: str) -> dict:
    """What SSH really does for this account, whichever file says it."""
    Path('/run/sshd').mkdir(mode=0o755, exist_ok=True)
    found = {}
    for line in _run(SSHD, '-T', '-C', f'user={account},host=localhost,addr=127.0.0.1,laddr=127.0.0.1,lport=22').splitlines():
        name, _, value = line.partition(' ')
        found.setdefault(name, value)
    return found


def port() -> int:
    return int(effective('root').get('port', '22'))


def _reload() -> None:
    _run('systemctl', 'try-reload-or-restart', 'ssh.service')


def others(state: dict) -> list[str]:
    """Accounts of people that can sign in now and cannot afterwards."""
    listed = {user['account'] for user in state['users']}
    return sorted(entry.pw_name for entry in pwd.getpwall() if 1000 <= entry.pw_uid < 60000 and Path(entry.pw_shell).name not in NOLOGIN
                  and entry.pw_shell and entry.pw_name not in listed)


def turn_on() -> None:
    """On trial. Raises Refused, with the old settings back, when SSH would not do what the file says."""
    if not CONFIG.parent.is_dir():
        raise Refused('/etc/ssh/sshd_config does not read the folder sshd_config.d, so nothing was changed')
    change_journal.before_file(str(CONFIG))
    state = load()
    _run('systemctl', 'stop', TIMER + '.timer', check=False)
    _run('systemctl', 'reset-failed', TIMER + '.service', check=False)
    state['trial'] = int(time.time()) + TRIAL
    save(state)
    # The timer needs nothing but a shell, so it also works when melSanKel does not.
    _run('systemd-run', '--quiet', f'--unit={TIMER}', f'--on-active={TRIAL}', '--timer-property=AccuracySec=1s', '/bin/sh', '-c',
         f'rm -f {CONFIG}; systemctl try-reload-or-restart ssh.service; /usr/local/bin/mlsk internal ssh-back')
    try:
        fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, 'w') as stream:
            stream.write(TEXT)
        os.chmod(CONFIG, 0o644)
        for account in ('root', *(user['account'] for user in state['users'])):
            now = effective(account)
            wrong = [name for name, wanted in SETTINGS.items() if now.get(name, '').casefold() != wanted]
            if wrong:
                raise Refused(f'Another setting of SSH on this server wins over the safe one: {wrong[0]} {now.get(wrong[0], "")}. Look in /etc/ssh')
            if '.ssh/authorized_keys' not in now.get('authorizedkeysfile', '').split():
                raise Refused('SSH on this server looks for keys in another place than usual. Look for AuthorizedKeysFile in /etc/ssh')
        _reload()
    except BaseException:
        go_back()
        raise


def go_back() -> bool:
    """The old settings. True when something was on trial. Can be called again after the timer did it."""
    state = load()
    if not state['trial']:
        return False
    CONFIG.unlink(missing_ok=True)
    change_journal.rollback_file(str(CONFIG))
    _reload()
    save({**state, 'trial': None})
    _run('systemctl', 'stop', TIMER + '.timer', check=False)
    return True


def overdue() -> bool:
    """The trial ended while the server was off, or the timer already deleted the file."""
    trial = load()['trial']
    return bool(trial) and (time.time() >= trial or not is_on())


def keep() -> bool:
    """Confirmed. False when the old settings came back in the meantime."""
    _run('systemctl', 'stop', TIMER + '.timer', check=False)
    state = load()
    if not state['trial'] or not is_on():
        go_back()
        return False
    change_journal.after_file(str(CONFIG))
    save({**state, 'trial': None})
    return True


LOG = ('_COMM=sshd', '+', '_COMM=sshd-session')  # the newer versions sign people in with a program of its own
SIGN_IN = re.compile(r'^(\d+)\.\d+ .*?: Accepted (\S+) for (\S+) from \S+ port \d+ ssh2(?:: \S+ (SHA256:\S+))?')


def _sign_ins(since: float) -> list[tuple]:
    """(when, account, how, fingerprint of the key) from the log of SSH itself."""
    log = _run('journalctl', '--quiet', '--no-pager', '--output=short-unix', f'--since=@{int(since)}', '--grep=^Accepted ', *LOG, check=False)
    return [(int(match[1]), match[3], match[2], match[4]) for match in map(SIGN_IN.match, log.splitlines()) if match]


def signed_in(account: str, since: float) -> str | None:
    """How somebody signed in with SSH after that moment: `key`, `password` or not at all."""
    fingerprints, found = {one['fingerprint'] for one in keys(account)}, None
    for _, who, how, fingerprint in _sign_ins(since):
        if who == account and how == 'publickey' and fingerprint in fingerprints:
            return 'key'
        if who == account and how != 'publickey':
            found = 'password'
    return found


def last_sign_ins() -> dict:
    """{account: when}. The log of the system goes away after a while, on some systems with every restart, so the newest time is kept."""
    file = STATE.with_name(SEEN)
    try:
        before = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        before = {}
    seen, now = dict(before.get('seen', {})), int(time.time())
    try:
        for when, account, *_ in _sign_ins(before.get('looked', 0)):
            seen[account] = max(when, seen.get(account, 0))
        _write(file, {'looked': now, 'seen': seen})
    except (OSError, RuntimeError):
        pass  # the next look finds them
    return seen


# --- for others --------------------------------------------------------------------------------------------------------------------------------

def as_data() -> dict:
    """The state for another program, without names of files, addresses or the text beside a key."""
    state, seen = load(), last_sign_ins()

    def moment(account):
        return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(seen[account])) if account in seen else None
    return {'version': 1, 'on': is_on() and not state['trial'], 'trial': bool(state['trial']),
            'users': [{**{name: user[name] for name in ('id', 'name', 'account', 'type')},
                       'last_sign_in': moment(user['account']),
                       'keys': [{'kind': key['kind'], 'fingerprint': key['fingerprint']} for key in keys(user['account'])] if exists(user['account']) else []}
                      for user in state['users']]}


def undo() -> list[dict]:
    """For the removal, after the journal has put the file back. The accounts stay, somebody may need them to sign in."""
    if not STATE.exists():
        return []
    try:
        if load()['trial']:
            go_back()
        for account in staying():
            _run('gpasswd', '-d', account, 'docker', check=False)
        _run('systemctl', 'try-reload-or-restart', 'ssh.service', check=False)
        if not is_on():  # somebody changed the file, so it is still there and needs the group
            _run('groupdel', GROUP, check=False)
            STATE.unlink(missing_ok=True)
            STATE.with_name(SEEN).unlink(missing_ok=True)
    except (OSError, RuntimeError, ValueError) as error:
        return [{'path': str(CONFIG), 'status': 'MANUAL_REVIEW', 'detail': str(error)}]
    return []


def staying() -> list[str]:
    """Accounts that melSanKel made for people who can sign in."""
    try:
        return [user['account'] for user in load()['users'] if user['made'] and exists(user['account'])]
    except (OSError, ValueError):
        return []
