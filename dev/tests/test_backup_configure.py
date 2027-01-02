#!/usr/bin/env python3
"""The backup questions with scripted answers: where, the key, the details; defaults for the rest; schedule, removal (43.2)."""
import io, json, sys, tempfile
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import backup_configure as wizard
import backup_inventory
import backup_manager as manager
import backup_settings as rules


def answers(*values):
    queue = list(values)
    def fake(prompt=''):
        if not queue:
            raise EOFError('the test ran out of answers at: ' + prompt)
        return queue.pop(0)
    return fake, queue


class Setup:
    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name).resolve()
        self.root, self.home = base / 'stacks', base / 'home'
        (self.root / '_lab').mkdir(parents=True)
        self.home.mkdir()
        self.disks = []
        self.stack = ExitStack()
        cfg = {'system': {'username': 'tester', 'timezone': 'Europe/Ljubljana', 'uid': 0, 'gid': 0}}
        for item in (patch.object(manager, 'root', return_value=self.root), patch.object(manager, 'configured', return_value=cfg),
                     patch.object(wizard, 'home', return_value=str(self.home)),
                     patch.object(backup_inventory, 'mount_identity', return_value={'target': '/', 'source': 'x', 'fstype': 'ext4', 'uuid': ''}),
                     patch.object(backup_inventory, 'check_expected_mount'), patch.object(wizard.host_storage, 'disks', lambda *_: (self.disks, [])),
                     patch.object(wizard.host_storage, '_chosen', '')):
            self.stack.enter_context(item)
        return self

    def __exit__(self, *exc):
        self.stack.close()
        self.temp.cleanup()

    def ask(self, *values):
        fake, queue = answers(*values)
        self.queue = queue
        return patch('builtins.input', fake), patch('getpass.getpass', fake)


def run(setup, call, *values):
    first, second = setup.ask(*values)
    out = io.StringIO()
    with first, second, redirect_stdout(out), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '200'}):
        result = call()
    return result, ' '.join(out.getvalue().split())


KEY = 'AGE-SECRET-KEY-1TESTONLY'


def step(s, *values, before=None, fail=(), connected=False):
    """Step 9 with stand-ins for the key and the tests. Returns the saved settings, the screen, and what happened in which order."""
    log, saved, failures = [], [], list(fail)

    def configure(name, root):
        log.append('details ' + name)
        print('SAMBA SHARE')

    def test_remote(name, key):
        log.append('test ' + name)
        assert key == KEY
        if failures:
            raise failures.pop(0)

    def test_local(key):
        log.append('test local')
        assert key == KEY

    def obtain():
        log.append('key')
        return KEY
    if before is not None:
        manager.atomic_text(manager.settings_path(), rules.dump(before))
    with patch.object(wizard, 'save', side_effect=lambda data: saved.append(json.loads(rules.dump(data)))), patch.object(wizard.Key, 'obtain', staticmethod(obtain)), \
         patch.object(manager, 'test_local', test_local), patch.object(manager, 'test_remote', test_remote), \
         patch.object(wizard.rclone_config, 'exists', return_value=connected), patch.object(wizard.rclone_config, 'configure', configure), \
         patch.object(wizard.os, 'geteuid', return_value=1000):
        try:
            result, text = run(s, wizard.setup, *values)
        except wizard.Paused:
            result, text = 'paused', ''
    assert not s.queue, s.queue
    return result, (saved[-1] if saved else None), text, log


# --- 1. local only: one question where, the folder with its default, and nothing about the schedule or the copies -------------
with Setup() as s:
    result, data, text, log = step(s, '1', '1')
    assert result is True and rules.selected(data) == ['local'] and Path(data['local']['path']).parent == s.home / 'melSanKel_backups'
    assert (s.home / 'melSanKel_backups').is_dir() and oct((s.home / 'melSanKel_backups').stat().st_mode & 0o777) == '0o700'
    assert data['schedule'] == {'every': 'day', 'time': '03:00'} and data['retain'] == {'local': 7} and data['limits'] == {'local': 0}
    assert data['tested'] == ['local'] and log == ['key', 'test local'], log
    assert 'Where should it go? You can enter more numbers, for example 1 2. [1] Local folder [2] Samba share or NAS [3] Another server or NAS (SFTP) [4] No backups' in text, text
    assert '[1] On the disk of this server, ' in text and f'free {s.home}/melSanKel_backups If this disk fails, you lose your data and the backups. [2] Another folder' in text, text
    assert text.count('If this disk fails') == 1 and '✓ The local folder works' in text, 'the list said it already'
    for word in ('How often', 'time', 'copies', 'maximum', 'rclone', 'encryption'):
        assert word not in text, word

# --- 2. both: every destination is tested right after its details; a wrong folder is explained --------------------------------
with Setup() as s:
    result, data, text, log = step(s, '1 2', '2', 'backups', '2', str(s.home / 'copies'))
    assert rules.selected(data) == ['local', 'samba'] and data['retain'] == {'local': 7, 'samba': 30} and data['tested'] == ['local', 'samba']
    assert log == ['key', 'test local', 'details samba', 'test samba'], log
    assert '! If this disk fails, you lose your data and the backups.' in text, 'a typed folder'
    assert 'starting with /' in text and text.index('LOCAL FOLDER') < text.index('The local folder works') < text.index('SAMBA SHARE') < text.index('The Samba share works')

# --- 2a. Samba only; a share that does not work is entered again, or the installation pauses ----------------------------------
with Setup() as s:
    refused = RuntimeError('the user name or the password was refused by 192.0.2.9')
    result, data, text, log = step(s, '2', '1', '1', fail=[refused, RuntimeError('the share does not exist on 192.0.2.9. Its name may have changed')])
    assert log == ['key', 'details samba', 'test samba', 'details samba', 'test samba', 'details samba', 'test samba'], log
    assert '✗ The Samba share did not accept the username or password. [1] Enter the connection again [2] Pause installation' in text, text
    assert '✗ The Samba share does not work: the share does not exist on 192.0.2.9. Its name may have changed.' in text, text
    assert data['tested'] == ['samba']
    closed = wizard._problem('samba', RuntimeError(wizard.rclone_config.reason('connect: connection refused', '192.0.2.9')))
    assert closed == ('The Samba share does not work: the computer 192.0.2.9 does not accept connections. '
                      'Check that file sharing is on and that its firewall allows it.'), closed
with Setup() as s:
    result, data, _, log = step(s, '2', '2', fail=[refused])
    assert result == 'paused' and data['tested'] == []
    # started again with the same share: its details are saved but never worked, so they are entered again
    result, second, _, log = step(s, '2', before=data, connected=True)
    assert log == ['key', 'details samba', 'test samba'] and second['tested'] == ['samba'], log
    # one that worked before is only tested
    half = {**json.loads(rules.dump(rules.new_settings(local={'path': str(s.home / 'b'), 'mount': {}}, remotes=['samba']))), 'tested': ['samba']}
    _, _, text, log = step(s, '1 2', '3', before=half, connected=True)
    assert log == ['key', 'test local', 'test samba'] and 'SAMBA SHARE' in text, (log, text)
    # started again, it asks where once more: a share that does not work can be left out
    result, data, text, log = step(s, '1', '1', before=data)
    assert result is True and rules.selected(data) == ['local'] and data['tested'] == ['local']
    # and the folder of the first time can be kept
    data['tested'] = []
    result, again, _, _ = step(s, '1', '3', before=data)
    assert again['local']['path'] == data['local']['path']
    # a step that was finished asks nothing
    assert step(s, before=again)[1:] == (None, '', [])

# --- 2c. the disks of the server: what is on them already, and the folder on the chosen one -------------------------------------
with Setup() as s:
    first, second = s.home / 'server-backup', s.home / 'backup'
    first.mkdir(), second.mkdir()
    s.disks = [{'path': str(first), 'total': 48.9 * rules.GIB, 'free': 46.4 * rules.GIB}, {'path': str(second), 'total': 245 * rules.GIB, 'free': 232.5 * rules.GIB}]
    cfg = {**manager.configured(), 'extras': {'services': 'urbackup', 'urbackup_place': str(second)}}
    other = {'target': str(first), 'source': '/dev/sdb', 'fstype': 'ext4', 'uuid': 'b'}
    with patch.object(manager, 'configured', return_value=cfg), \
         patch.object(backup_inventory, 'mount_identity', lambda path: other if str(path).startswith((str(first), str(second))) else {'target': '/', 'source': '/dev/sda', 'fstype': 'ext4', 'uuid': 'a'}):
        _, data, text, _ = step(s, '1', '1')
    assert Path(data['local']['path']).parent == first and data['local']['mount'] == other
    assert 'Where on this server should its backups go? Best on a disk that does not hold your data. [1] ' + str(first) in text, text
    assert '48.9 GiB, 46.4 GiB free [2] ' + str(second) in text and '232.5 GiB free UrBackup keeps the backups of the computers here. [3] On the disk of this server' in text, text
    assert text.count('If this disk fails') == 1 and text.index('[3]') < text.index('If this disk fails') < text.index('[4] Another folder'), text

# --- 2b. the schedule, the copies and the limits of an answers file are still used ---------------------------------------------
import answers as prepared_answers
with Setup() as s:
    prepared_answers.install(prepared_answers.Store({'backup_time': '04:15', 'backup_retain_samba': 10, 'backup_limit_samba': 20, 'backup_local_folder': str(s.home / 'b')}))
    try:
        _, data, _, _ = step(s, '1 2')
    finally:
        prepared_answers.reset()
    assert data['schedule'] == {'every': 'day', 'time': '04:15'} and data['retain'] == {'local': 7, 'samba': 10}
    assert data['limits'] == {'local': 0, 'samba': 20 * rules.GIB} and Path(data['local']['path']).parent == s.home / 'b'
print('WIZARD OK: one question where, key, details and test per destination, defaults, answers file, start again')

# --- 3. no backups needs an explicit decision, and can be undone ----------------------------------------------------------------
with Setup() as s:
    result, data, text, log = step(s, '4', '1')
    assert result is True and rules.selected(data) == [] and log == [], 'no destination, no recovery key (10.2)'
    assert 'Without a backup your data cannot be restored' in text and 'Set them up later with: mlsk backup configure' in text
with Setup() as s:
    _, data, _, _ = step(s, '4', '2', '1', '1')
    assert rules.selected(data) == ['local']
print('NO BACKUPS OK: an explicit decision, no key, can choose again')

# --- 3a. a weekly schedule, own retention and a limit: mlsk backup configure ----------------------------------------------------
with Setup() as s:
    data = rules.new_settings(local={'path': str(s.home / 'b'), 'mount': {}}, remotes=['samba'])
    schedule, _ = run(s, wizard.ask_schedule, '2', '3', '04:15')
    assert schedule == {'every': 'week', 'day': 'wed', 'time': '04:15'} and rules.sentence(schedule) == 'Backups run every Wednesday at 04:15'
    run(s, lambda: wizard.ask_retention(data), '14', '20', '10', '')
    assert data['retain'] == {'local': 14, 'samba': 10} and data['limits'] == {'local': 20 * rules.GIB, 'samba': 0}
    assert rules.sentence(rules.new_settings()['schedule']) == 'Backups run every day at 03:00'

# --- 4. the advanced schedule is checked by systemd and refuses more than once a day -----------------------------------------
with Setup() as s:
    def analyze(expression):
        if expression == 'hourly':
            raise ValueError('a backup stops every service, Pi-hole included, so it can run once a day at most.')
        return 3 * 86400
    with patch.object(wizard, 'analyze_calendar', side_effect=analyze):
        schedule, text = run(s, wizard.ask_schedule, '3', 'hourly', 'Mon,Thu *-*-* 04:30:00')
    assert schedule == {'every': 'custom', 'calendar': 'Mon,Thu *-*-* 04:30:00', 'interval_s': 3 * 86400}
    assert 'once a day at most' in text
print('SCHEDULE OK: advanced calendar checked, shorter than a day refused')

# --- 5. removing a destination (43.2) ---------------------------------------------------------------------------------------------
def prepared(s):
    data = rules.new_settings(local={'path': str(s.home / 'b'), 'mount': {}}, remotes=['samba'])
    data['tested'] = ['local', 'samba']
    (s.home / 'b').mkdir()
    manager.atomic_text(manager.settings_path(), rules.dump(data))
    return data

with Setup() as s, patch.object(wizard, 'save') as save:
    data = prepared(s)
    deleted, forgotten = [], []
    changed = {'timer': False, 'new': ['samba']}
    with patch.object(manager, 'reachable', return_value=True), patch.object(manager, 'delete_remote_copies', side_effect=lambda n: deleted.append(n)), \
         patch.object(manager, 'forget_remote', side_effect=forgotten.append):
        # keep the copies
        _, text = run(s, lambda: wizard.remove_destination(data, 'samba', changed), '1')
    assert data['remotes'] == [] and 'samba' not in data['retain'] and 'samba' not in data['tested'] and not deleted and forgotten == ['samba']
    assert changed['timer'] and 'samba' not in changed['new'] and 'were left there' in text
    assert rules.selected(data) == ['local'], 'the local destination and the key stay'

with Setup() as s, patch.object(wizard, 'save'):
    data = prepared(s)
    deleted = []
    with patch.object(manager, 'reachable', return_value=True), patch.object(manager, 'delete_remote_copies', side_effect=deleted.append), patch.object(manager, 'forget_remote'):
        # delete the copies: the name must be typed
        try:
            run(s, lambda: wizard.remove_destination(data, 'samba', {'timer': False, 'new': []}), '2', 'yes')
        except RuntimeError as exc:
            assert 'nothing was removed' in str(exc).lower() and not deleted and data['remotes'] == ['samba']
        else:
            raise AssertionError('deleting needs the typed name')
        run(s, lambda: wizard.remove_destination(data, 'samba', {'timer': False, 'new': []}), '2', 'samba share')
    assert deleted == ['samba'] and data['remotes'] == []

with Setup() as s, patch.object(wizard, 'save'):
    data = prepared(s)
    with patch.object(manager, 'reachable', return_value=False), patch.object(manager, 'delete_remote_copies') as delete, patch.object(manager, 'forget_remote'):
        _, text = run(s, lambda: wizard.remove_destination(data, 'samba', {'timer': False, 'new': []}), '1')
        assert 'cannot be deleted' in text and not delete.called, 'an unreachable destination only offers to keep the copies'

with Setup() as s, patch.object(wizard, 'save'):
    # the last destination: backups off, key stays, the owner must confirm
    data = rules.new_settings(local={'path': str(s.home / 'b'), 'mount': {}})
    (s.home / 'b').mkdir()
    manager.atomic_text(manager.public_path(), 'age1abc\n')
    _, text = run(s, lambda: wizard.remove_destination(data, 'local', {'timer': False, 'new': []}), '1', '1')
    assert data['local'] is None and rules.selected(data) == [] and 'Without a backup your data cannot be restored' in text
    assert manager.public_path().exists(), 'the recovery key stays so old copies can be restored'
print('REMOVE OK: keep or delete copies (typed name, reachable only), last destination confirmed')

# --- 6. a new destination is tested with the key typed once; failure offers a retry or a cancel -----------------------------
with Setup() as s, patch.object(wizard, 'save'), patch.object(wizard, 'mark_tested'):
    data = rules.new_settings(local={'path': str(s.home / 'b'), 'mount': {}})
    data['tested'] = ['local']
    tests, configured = [], []
    attempts = {'n': 0}
    def test_remote(name, key):
        attempts['n'] += 1
        tests.append((name, key))
        if attempts['n'] == 1:
            raise RuntimeError('connection refused')
    key = lambda: 'AGE-SECRET-KEY-1TEST'
    with patch.object(manager, 'test_remote', side_effect=test_remote), patch.object(wizard.rclone_config, 'exists', return_value=False), \
         patch.object(wizard.rclone_config, 'configure', side_effect=lambda n, r: configured.append(n)):
        changed = {'timer': False, 'new': []}
        _, text = run(s, lambda: wizard.add_destination(data, 'samba', key, changed), '', '', '1')
    assert tests == [('samba', 'AGE-SECRET-KEY-1TEST')] * 2 and configured == ['samba', 'samba'] and changed['new'] == ['samba']
    assert '✗ The Samba share does not work: connection refused. [1] Enter the connection again [2] Cancel' in text and data['revision'], text
    assert 'AGE-SECRET-KEY' not in text, 'the key never appears in the output'
print('ADD OK: tested with the key from memory, retry after a failed connection')

# --- 7. step 9 end to end with real age: questions, key shown once and typed back once, local test with that key --------------
import shutil
if shutil.which('age') and shutil.which('age-keygen'):
    with Setup() as s, patch.object(wizard.os, 'geteuid', return_value=1000), patch.object(wizard, 'write_monitor', create=True), patch('backup_timer.write_monitor'):
        key, public = manager.generate_key()
        typed = []
        def secret(prompt=''):
            typed.append(prompt)
            return key
        first, _ = s.ask('1', '1')
        out = io.StringIO()
        with first, patch('getpass.getpass', secret), patch.object(manager, 'generate_key', return_value=(key, public)), \
             patch.object(manager, 'local_directory', side_effect=lambda: Path(json.loads(manager.settings_path().read_text())['local']['path'])), redirect_stdout(out), \
             patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '200'}):
            assert wizard.setup() is True
        assert len(typed) == 1 and 'confirm' in typed[0], 'the key is typed back once, never for the local test'
        data = manager.settings()
        assert data['tested'] == ['local'] and manager.public_path().read_text().strip() == public and manager.verified_marker().exists()
        text = ' '.join(out.getvalue().split())
        assert key in text, 'the key is shown once so that it can be saved'
        assert text.index('Where should it go') < text.index('RECOVERY KEY') < text.index('LOCAL FOLDER') < text.index('The local folder works')
        assert text.count('✓ Recovery key confirmed') == 1 and 'Vaultwarden alone is not enough, because it runs on this server' in text
        # a rerun types nothing: the settings are tested and the key is verified
        typed.clear()
        first, _ = s.ask()
        with first, patch('getpass.getpass', secret), redirect_stdout(io.StringIO()):
            assert wizard.setup() is True
        assert typed == []
# --- 8. saved settings that name a destination this version no longer has: the installation asks again (no backup exists yet) --
with Setup() as s:
    manager.atomic_text(manager.settings_path(), json.dumps({**rules.new_settings(), 'remotes': ['gdrive']}))
    result, data, text, _ = step(s, '1', '1')
    assert result is True and rules.selected(data) == ['local'], data
    assert 'cannot be used' in text and 'does not have: gdrive' in text and 'Run:' not in text and text.index('gdrive') < text.index('Where should it go')
print('RECOVERY OK: with unusable settings the installation asks again')
# --- 9. the destinations: names and places in two columns; the last choice ends the command, and inside the settings it leads back
for leave in ('Done', 'Back'):
    out = io.StringIO()
    data = {**rules.new_settings(), 'local': {'path': '/home/rpi/backups', 'mount': {}}, 'remotes': ['samba']}
    with patch.object(wizard, 'choice', lambda allowed, **_: allowed[-1]), patch.object(manager, 'location', lambda name: '//SERVER/share'), redirect_stdout(out):
        wizard.destinations_menu(data, None, {}, leave)
    assert out.getvalue().endswith(f'\n  [1] Local folder  /home/rpi/backups\n  [2] Samba share   //SERVER/share\n  [3] SFTP server   not set up\n  [4] {leave}\n\n'), out.getvalue()

# --- 10. mlsk backup configure: the state in columns, the schedule can stay, sudo only when the timer is not right yet
def configure(s, data, *values, current=False, sudo=0):
    manager.atomic_text(manager.settings_path(), rules.dump(data))
    calls, out = [], io.StringIO()
    first, second = s.ask(*values)
    with first, second, redirect_stdout(out), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}), patch.object(wizard.os, 'geteuid', return_value=1000), \
         patch('backup_timer.current', return_value=current), patch('backup_timer.write_monitor'), patch.object(manager, 'location', lambda name: '//SERVER/share'), \
         patch.object(wizard.subprocess, 'run', side_effect=lambda argv, **_: calls.append(argv) or wizard.subprocess.CompletedProcess(argv, sudo)):
        wizard.configure()
    assert not s.queue
    return manager.settings(), out.getvalue(), calls


with Setup() as s:
    data = {**rules.new_settings(local={'path': '/home/rpi/backups', 'mount': {}}, remotes=['samba']), 'tested': ['local', 'samba']}
    data['schedule'] = {'every': 'custom', 'calendar': '*-*-* 03:00:00', 'interval_s': 86400}
    data['retain']['samba'], data['limits']['samba'] = 1, 50 * rules.GIB
    saved, text, calls = configure(s, data, '4')
    assert not calls and '''
  Local folder  /home/rpi/backups
                keeps 7 backups, no size limit

  Samba share   //SERVER/share
                keeps 1 backup, at most 50 GiB

  Schedule      every day at 03:00

  [1] Destinations
''' in text, text
    # looked at and kept: nothing changes and nobody asks for a password
    saved, text, calls = configure(s, data, '2', '4', '4', current=True)
    assert '  [4] Keep it: every day at 03:00\n' in text and saved['schedule'] == data['schedule'] and not calls and 'sudo' not in text, text
    # another time: the timer is set with sudo, once
    saved, text, calls = configure(s, data, '2', '1', '05:00', '4')
    assert saved['schedule'] == {'every': 'day', 'time': '05:00'} and calls == [['sudo', 'mlsk', 'backup', 'timer']] and 'every day at 05:00' in text
    # how many copies: asked under the name of the destination
    asked = []
    with patch.object(wizard, 'ask', side_effect=lambda what, **kw: asked.append((what, kw['default'])) or str(kw['default'] or '')):
        saved, text, calls = configure(s, data, '3', '4')
    assert asked == [('copies to keep', 7), ('maximum space in GiB (Enter = no limit)', None), ('copies to keep', 1), ('maximum space in GiB (0 = no limit)', 50)]
    assert text.index('\n\n  Local folder\n') < text.index('\n\n  Samba share\n') and not calls and saved['limits'] == {'local': 0, 'samba': 50 * rules.GIB}, text
    # a limit that is set: Enter keeps it, 0 takes it away
    saved, text, _ = configure(s, data, '3', '', '', '', '', '4')
    assert saved['limits']['samba'] == 50 * rules.GIB
    saved, text, _ = configure(s, data, '3', '', '', '', '-1', '0', '4')
    assert saved['limits'] == {'local': 0, 'samba': 0}, saved['limits']
    assert ' '.join(text.split()).count('0 means no limit.') == 1 and text.count('keeps 1 backup, no size limit') == 1, text
    # no destination: said first, and still a schedule
    _, text, _ = configure(s, rules.new_settings(), '4')
    assert 'Backups: not configured.' in text and '  Schedule  every day at 03:00\n' in text, text
print('CONFIGURE OK: state in columns, a schedule that stays, sudo only for a new one, copies per destination')
print('DESTINATIONS OK: two columns, and the way out has the right name')
print('SETUP OK: destinations, key shown once, typed once, tested with that key, resumable')

# A new disk belongs to root (found on the Debian VM): only the folder of this server is made with sudo.
with Setup() as setup:
    disk, calls = Path(setup.temp.name).resolve() / 'disk', []
    disk.mkdir()
    real = Path.mkdir

    def mkdir(self, *args, **more):
        if self.parent == disk:
            raise PermissionError(13, 'Permission denied')
        return real(self, *args, **more)

    def sudo(argv, **_more):
        calls.append(argv)
        real(Path(argv[-1]))
        return wizard.subprocess.CompletedProcess(argv, 0)
    with patch.object(Path, 'mkdir', mkdir), patch.object(wizard.subprocess, 'run', sudo):
        wizard._make_folder(disk / 'server_1a', {'target': str(disk)})
        assert calls == [['sudo', 'install', '-d', '-m', '700', '-o', '0', '-g', '0', str(disk / 'server_1a')]], calls
        try:
            wizard._make_folder(disk / 'other', {'target': '/'})
        except ValueError as error:
            assert 'Choose another folder' in str(error)
        else:
            raise AssertionError('sudo is only for a disk of its own')
print('NEW DISK OK')
