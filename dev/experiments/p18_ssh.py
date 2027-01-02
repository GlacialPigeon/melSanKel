"""See p18_ssh.sh. Runs as root. Nina installed melSanKel, Drago gets access to the server."""
import os
import pwd
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pexpect

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
os.environ.pop('MLSK_CONFIG', None)
STACKS, KEYS = Path('/opt/stacks'), Path('/root/p18')
PASSWORD = 'only-for-this-test-1'
OPTIONS = ['-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null', '-o', 'LogLevel=ERROR', '-o', 'ConnectTimeout=5', '-o', 'IdentitiesOnly=yes']
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    probe.connect(('9.9.9.9', 53))
    HERE = probe.getsockname()[0]


def ok(text):
    print('OK    ' + text, flush=True)


def run(*command, **options):
    return subprocess.run([str(part) for part in command], check=True, capture_output=True, text=True, **options).stdout


def key(name):
    file = KEYS / name
    if not file.exists():
        run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', f'{name} laptop', '-f', file)
    return file


def with_key(account, name, command='true'):
    return subprocess.run(['ssh', *OPTIONS, '-o', 'BatchMode=yes', '-i', str(key(name)), f'{account}@{HERE}', command], capture_output=True, text=True, timeout=30)


def with_password(account, password=PASSWORD):
    return subprocess.run(['sshpass', '-p', password, 'ssh', *OPTIONS, '-o', 'PubkeyAuthentication=no', f'{account}@{HERE}', 'true'], capture_output=True, text=True, timeout=30).returncode == 0


def window(account, name):
    """A terminal on the computer of somebody, signed in with the key."""
    child = pexpect.spawn('ssh', ['-t', *OPTIONS, '-i', str(key(name)), f'{account}@{HERE}'], encoding='utf-8', timeout=40, dimensions=(50, 120))
    child.logfile_read = sys.stdout
    return child


def sudo(child, command, password):
    child.sendline(command)
    if child.expect([r'password for \w+:', r'.+\n.+\n']) == 0:
        child.sendline(password)


# --- the server, as the installation leaves it
KEYS.mkdir(mode=0o700, exist_ok=True)
Path('/etc/ssh/sshd_config.d/50-test.conf').write_text('PasswordAuthentication yes\nPermitRootLogin yes\n')  # as some providers have it
run('systemctl', 'restart', 'ssh.service')
if subprocess.run(['getent', 'group', 'docker'], capture_output=True).returncode:
    run('groupadd', 'docker')
run('useradd', '-m', '-s', '/bin/bash', '-G', 'sudo,docker', 'nina')
run('chpasswd', input=f'nina:{PASSWORD}\nroot:{PASSWORD}\n')
nina = pwd.getpwnam('nina')
from _sample_config import sample_config
import setup_config
config = sample_config('nina', uid=nina.pw_uid, gid=nina.pw_gid, ip=HERE)
config['system']['architecture'] = os.uname().machine
file = Path(nina.pw_dir) / '.config/melsankel/config.toml'
setup_config.save(file, config)
(STACKS / '_lab').mkdir(parents=True)
(STACKS / '_lab/apps.json').write_text('[]')
run('bash', '-c', f'die(){{ echo "$*"; exit 1; }}; source {ROOT}/scripts/lab-sources.sh; lab_install_sources {ROOT} {STACKS}/_lab')
import history
history.installed(STACKS, 'test')
run('chown', '-R', 'nina:nina', file.parent.parent, STACKS)
Path('/etc/melsankel-config-path').write_text(str(file) + '\n')
Path('/usr/local/bin/mlsk').write_text(f'#!/usr/bin/env bash\nexec /usr/bin/python3 {STACKS}/_lab/labctl.py "$@"\n')
os.chmod('/usr/local/bin/mlsk', 0o755)
import change_journal
import ssh_access
import watch
assert with_password('nina') and with_password('root')
ok('everybody signs in with a password before')

# --- nobody answers
ssh_access.first_user('nina')
ssh_access.TRIAL = 6
ssh_access.turn_on()
assert ssh_access.is_on() and not with_password('nina') and not with_password('root')
time.sleep(15)
assert not ssh_access.is_on() and with_password('nina') and ssh_access.load()['trial'] is None, ssh_access.load()
assert not [item for item in change_journal.plan() if item['path'] == str(ssh_access.CONFIG)]
ok('without an answer the old settings come back by themselves, and the journal is clean')
ssh_access.TRIAL = 300
ssh_access.turn_on()
ssh_access.save({**ssh_access.load(), 'trial': int(time.time()) - 1})  # as after a restart in the middle
run('systemctl', 'stop', ssh_access.TIMER + '.timer')
run('/usr/local/bin/mlsk', 'internal', 'ssh-back')
assert not ssh_access.is_on() and with_password('nina')
ok('a restart in the middle does not leave the trial on')

# --- setup, as a person does it
run('gpasswd', '-d', 'nina', ssh_access.GROUP)
ssh_access.STATE.unlink()
run('runuser', '-u', 'nina', '--', 'rm', '-rf', nina.pw_dir + '/.ssh')
terminal = pexpect.spawn('sshpass', ['-p', PASSWORD, 'ssh', '-tt', *OPTIONS, '-o', 'PubkeyAuthentication=no', f'nina@{HERE}'], encoding='utf-8', timeout=40, dimensions=(50, 120))
terminal.logfile_read = sys.stdout
terminal.expect(r'\$ ')
terminal.sendline('mlsk ssh setup')
terminal.expect('password for nina:')
terminal.sendline(PASSWORD)
terminal.expect(r'Name \(optional\):')
terminal.sendline('')
terminal.expect('Paste it here:')
terminal.sendline(key('nina').read_text())
terminal.expect('This is the private key')
terminal.expect('Paste it here:')
terminal.sendline(key('nina').with_suffix('.pub').read_text().strip())
terminal.expect(r'only these can sign in:\s+nina')
terminal.expect('Choice:')
terminal.sendline('1')
terminal.expect('It is on')
terminal.expect('Waiting for the sign-in')
assert with_key('nina', 'nina').returncode == 0
terminal.expect('nina signed in with the key')
terminal.expect('SSH is safe now')
assert not with_password('nina') and not with_password('root')
run('bash', '-c', f'mkdir -p /root/.ssh; cat {KEYS}/nina.pub >> /root/.ssh/authorized_keys; chmod 600 /root/.ssh/authorized_keys')
assert with_key('root', 'nina').returncode != 0
ok('setup: only the key of Nina opens the server, not a password and not root')

# --- somebody else
terminal.expect(r'\$ ')
terminal.sendline('mlsk ssh add Drago Example')
terminal.expect('will control the whole server')
terminal.expect('Choice:')
terminal.sendline('1')
terminal.expect(r'Name \(optional\):')
terminal.sendline('drago')
terminal.expect('public key of Drago Example:')
terminal.sendline(key('nina').with_suffix('.pub').read_text().strip())
terminal.expect('nina uses this key')
terminal.expect('Two people on one computer')
terminal.expect('public key of Drago Example:')
terminal.sendline(key('drago').with_suffix('.pub').read_text().strip())
terminal.expect('ssh -i ~/.ssh/drago drago-example@')
terminal.expect(r'First password for sudo:\s+(\S+)')
first = terminal.match[1]
drago = window('drago-example', 'drago')
drago.expect('[Cc]urrent password:')
drago.sendline(first)
drago.expect('[Nn]ew password:')
drago.sendline(PASSWORD)
drago.expect('[Rr]etype new password:')
drago.sendline(PASSWORD)
if drago.expect([r'\$ ', pexpect.EOF]):  # SSH closes the window after the change on some systems
    print('failed after the first sign-in:', run('systemctl', 'list-units', '--failed', '--plain', '--no-legend').strip() or 'nothing')
    reading = watch.check_units(SimpleNamespace(host=watch.Host(STACKS)))[0]  # a person who has to choose a password is no failed service (123)
    assert 'user@' not in reading.detail, reading
    drago = window('drago-example', 'drago')
    drago.expect(r'\$ ')
ok('Drago signs in with his key and chooses his own password')
drago.sendline('mlsk history')
drago.expect('password for drago-example:')
drago.sendline(PASSWORD)
drago.expect('Drago Example can sign in with SSH')
drago.expect(r'\$ ')
drago.sendline('mlsk ssh --json')
drago.expect('"users"')
drago.expect('drago-example')
drago.expect(r'\$ ')
drago.sendline('sudo mlsk ssh add Drago Example')
drago.expect('This adds one more key')
drago.expect('public key of Drago Example:')
drago.sendline(key('drago2').with_suffix('.pub').read_text().strip())
drago.expect('can sign in with this key too')
drago.expect(r'\$ ')
entry = history.load(STACKS, history.CHANGES)[-1]
assert (entry['event'], entry['actor']['name']) == ('ssh.key_added', 'drago-example'), entry
assert (STACKS / '_lab/history-changes.jsonl').stat().st_uid == nina.pw_uid
drago.sendline('mlsk ssh')
drago.expect(r'nina\s+1 key\s+last sign-in 20')
drago.expect(r'Drago Example\s+drago-example\s+2 keys\s+last sign-in 20')
drago.expect(r'\$ ')
ok('Drago uses mlsk, and the history has his name')

terminal.expect(r'\$ ')
terminal.sendline('mlsk ssh remove Drago Example')
terminal.expect('has 2 keys')
terminal.expect('Choice:')
terminal.sendline('3')
terminal.expect('does not open the account')
assert with_key('drago-example', 'drago2').returncode != 0 and with_key('drago-example', 'drago').returncode == 0
terminal.expect(r'\$ ')
terminal.sendline('mlsk ssh remove nina')
terminal.expect('cannot remove yourself')
terminal.expect(r'\$ ')
terminal.sendline('mlsk ssh remove Drago Example')
terminal.expect('Choice:')
terminal.sendline('1')
terminal.expect('can no longer sign in')
drago.expect(pexpect.EOF, timeout=15)
assert with_key('drago-example', 'drago').returncode != 0
assert not set(run('id', '-nG', 'drago-example').split()) & {'sudo', 'docker', ssh_access.GROUP}
assert Path('/home/drago-example').is_dir()
failed = run('systemctl', 'list-units', '--failed', '--plain', '--no-legend')
assert 'user@' not in failed, failed
ok('Drago is out at once, his files are still there')
terminal.expect(r'\$ ')
terminal.sendline('mlsk ssh add Drago Example')
terminal.expect('Choice:')
terminal.sendline('1')
terminal.expect(r'Name \(optional\):')
terminal.sendline('')
terminal.expect('public key of Drago Example:')
terminal.sendline(key('drago').with_suffix('.pub').read_text().strip())
terminal.expect(r'First password for sudo:\s+(\S+)')
terminal.expect(r'\$ ')
assert len(ssh_access.load()['users']) == 2 and not ssh_access.load()['closed']
run('chage', '-d', '1', '-M', '-1', 'drago-example')
assert with_key('drago-example', 'drago').returncode == 0
ok('Drago comes back')

# --- the account of the installation, from another one
child = window('drago-example', 'drago')
child.expect(r'\$ ')
run('chpasswd', input=f'drago-example:{PASSWORD}\n')
child.sendline('mlsk ssh remove nina')
child.expect('password for drago-example:')
child.sendline(PASSWORD)
child.expect('goes on working with this account')
child.expect('Choice:')
child.sendline('1')
child.expect('can no longer sign in')
child.expect(r'\$ ')
assert with_key('nina', 'nina').returncode != 0
child.sendline('mlsk history')
child.expect('nina can no longer sign in')
ok('without Nina melSanKel still works for Drago')

# --- the removal of melSanKel
change_journal.restore_files()
assert ssh_access.undo() == []
assert not ssh_access.is_on() and not ssh_access.STATE.exists() and with_password('root') and with_password('drago-example')
assert subprocess.run(['getent', 'group', ssh_access.GROUP], capture_output=True).returncode
ok('after the removal SSH is as it was')

# --- the same person after a new installation: the list is gone, the closed account is still there (124)
public = ssh_access.read_key(key('drago').with_suffix('.pub').read_text().strip())
user, _ = ssh_access.add_user('Drago Example', public)
ssh_access.remove_user(user, False)
assert with_key('drago-example', 'drago').returncode != 0
ssh_access.STATE.unlink()
_, password = ssh_access.add_user('Drago Example', public)
assert password
run('chage', '-d', '1', '-M', '-1', 'drago-example')
assert with_key('drago-example', 'drago').returncode == 0
ok('an account that an earlier installation closed opens again')
