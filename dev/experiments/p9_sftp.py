"""P9, inside the container: the guided setup, an upload with check and retention, and what is said when something is wrong."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import backup_manager as manager
import backup_settings as rules
import plugins
import restore_install
from _sample_config import sample_config

sftp = plugins.get('backup_targets', 'sftp')


def other(command):
    return subprocess.run(['docker', 'exec', 'p9-open', 'sh', '-c', command], check=True, capture_output=True, text=True).stdout


def fails(function, *arguments):
    try:
        function(*arguments)
        return 'NOTHING'
    except (RuntimeError, ValueError) as error:
        return str(error)


os.environ['COLUMNS'] = '100'
for user, folder, writable in (('backup1', 'backups', True), ('nas', '/volume1/backups', True), ('nas', '/', False)):
    print('INFO  --', user, folder)
    other('for u in nas backup1; do : >/etc/ssh/keys/$u; done')
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        (root / '_lab').mkdir()
        config = sample_config()
        config['paths']['stacks_dir'] = str(root)
        config['system']['username'] = 'root'
        typed, choices = ['p9-open', '2222', user, folder if writable else '/etc'], []

        def answer(_valid=None, **_options):
            """The person: the fingerprint is right; the first check comes before the key is allowed, then it is."""
            choices.append(1)
            if len(choices) == 3:
                key = json.loads((root / 'key.json').read_text())
                other(f"echo '{key}' >/etc/ssh/keys/{user}")
            return '2' if len(choices) == 4 else '1'
        made = sftp.new_key

        def new_key():
            private, public = made()
            (root / 'key.json').write_text(json.dumps(public))
            return private, public
        with patch.object(sftp, 'ask', lambda *_a, **_k: typed.pop(0)), patch.object(sftp, 'choice', answer), patch.object(sftp, 'new_key', new_key), manager.context(root, config):
            if not writable:
                print('INFO ', fails(sftp.configure, root))
                continue
            sftp.configure(root)
            print('INFO ', sftp.location(root))
            key, public = manager.generate_key()
            manager.public_path().write_text(public)
            manager.settings_path().write_text(json.dumps(rules.new_settings(remotes=['sftp'])))
            with patch.object(manager, '_share_with_user'):
                manager.test_remote('sftp', key)
                print('OK    the encrypted test came back')
                for number in (1, 2, 3):
                    file = root / f'melsankel-2026120{number}T030000Z-full.tar.gz.age'
                    file.write_bytes(os.urandom(300000))
                    digest = subprocess.run(['sha256sum', file.name], cwd=root, capture_output=True, text=True, check=True).stdout
                    Path(str(file) + '.sha256').write_text(digest)
                    manager.upload(file, 'sftp')
                manager.retain_remote('sftp', 2)
                assert len(manager.remote_archives('sftp')) == 2, manager.remote_archives('sftp')
                assert manager.check_destinations()['sftp'][0] == 'ok'
                print('OK    upload, checksum, retention, weekly check')
                print('INFO  free space known:', 'free' in manager.rclone('about', manager.remote_path('sftp'), '--json', capture=True) if not fails(manager.rclone, 'about', manager.remote_path('sftp'), '--json') != 'NOTHING' else False)
            typed[:], choices[:] = ['p9-open', '2222', user, folder], []
            with patch.object(restore_install, 'choice', lambda _v: '1'):
                got = restore_install.from_target(sftp, root / 'home' if (root / 'home').mkdir() is None else root, {})
            assert got.name.startswith('melsankel-20261203'), got
            print('OK    a new server finds and downloads the newest one, with a key of its own')
            other(': >/etc/ssh/keys/' + user)
            refused = fails(manager.rclone, 'lsf', manager.remote_path('sftp'))
            print('INFO  key taken away:', refused)
            assert refused.startswith('The other device does not accept the key'), refused
            other(f"echo '{json.loads((root / 'key.json').read_text())}' >/etc/ssh/keys/{user}; rm /etc/ssh/ssh_host_*; ssh-keygen -A; kill -HUP 1")
            import time
            time.sleep(2)
            said = fails(manager.rclone, 'lsf', manager.remote_path('sftp'))
            print('INFO  another device answers:', said)
            assert said == sftp.CHANGED
print('OK    done')
