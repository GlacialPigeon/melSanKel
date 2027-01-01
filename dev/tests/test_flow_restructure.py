#!/usr/bin/env python3
"""Branch 4: the ten steps, the wizard without restore and e-mail, format version, registration, certificate e-mail.

Offline: no Docker, no network, no root. Prompts are answered by patched `input`.
"""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import setup_config as s
import host_storage
from _sample_config import sample_config
from _shell_fixture import fixture, executable, REPO


def flat(text):
    return ' '.join(text.split())


# --- 1. The main account is mlsk-admin, never the user of the system (B35) -----------------------------------------------------------
assert s.admin_email('x.duckdns.org') == 'mlsk-admin@x.duckdns.org'
config = sample_config(username='operator', domain='test-lab.duckdns.org')
assert 'email' not in config['domain']
config['notifications'] = {'channel': 'ntfy'}
s.validate(config)
for source in (ROOT / 'src/setup_config.py').read_text(), (ROOT / 'src/catalogue.py').read_text():
    assert "Email for Let's Encrypt notices" not in source and 'Enter a valid email address' not in source
import catalogue
catalogue.configure(config)
for made in (catalogue.password(), catalogue.typed_password()):
    assert re.fullmatch(r'[A-Za-z][A-Za-z0-9._-]{23}|[a-km-np-zA-HJ-NP-Z2-9]{12}', made), made
assert catalogue.ADMIN_EMAIL == 'mlsk-admin@test-lab.duckdns.org'
npm = next(a for a in catalogue.build() if a.slug == 'nginx-proxy-manager')
assert npm.env['INITIAL_ADMIN_EMAIL'] == 'mlsk-admin@test-lab.duckdns.org'
assert 'not a mailbox' in npm.login

# --- 2. The format version (18.2) ------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    target = Path(temp) / 'private' / 'config.toml'
    s.save(target, config)
    text = target.read_text()
    assert text.startswith('[meta]\nformat_version = %d\n' % s.FORMAT_VERSION)
    assert s.load(target)['meta']['format_version'] == s.FORMAT_VERSION
    old = text.replace('[meta]\nformat_version = %d\n\n' % s.FORMAT_VERSION, '')
    target.write_text(old)
    os.chmod(target, 0o600)
    try:
        s.load(target)
    except s.StaleFormat as error:
        message = str(error)
        assert 'another version' in message and 'bash install.sh uninstall' in message and 'install again' in message
    else:
        raise AssertionError('A configuration without the format version must be refused')
    assert 'domain' in s.load(target, allow_stale=True)       # removal and diagnostics still read it
    # the setup checkpoint of another version is not read; the questions are asked again
    checkpoint = Path(temp) / 'private' / 'setup-progress.json'
    checkpoint.write_text('{"version": 1, "identity": {}, "answers": {"source": "2"}}')
    os.chmod(checkpoint, 0o600)
    progress = s._InitialSetupProgress(target, config['system'])
    assert progress.values == {} and not checkpoint.exists()
assert (ROOT / 'src/phase_state.py').read_text().count('WORKFLOW_VERSION = 8') == 1

# --- 3. The wizard: no restore, no e-mail; the questions, the summary, the checklist ------------------------------
found = {'system': config['system'], 'network': {'interface': 'eth0', 'host_ip': '192.0.2.20', 'gateway': '192.0.2.1'},
         'diagnostics': {'model': 'Raspberry Pi 4'},
         'support': {'status': 'supported', 'family': 'debian', 'codename': 'trixie', 'label': 'Debian GNU/Linux 13 (trixie)',
                     'found': 'Debian GNU/Linux 13 (trixie) on arm64', 'architecture': 'arm64'}}


import dhcp_probe
dhcp_probe._PRESENT['eth0'] = True


def run_wizard(answers, *, system='netplan', memory=4 * 1024**3, storage=('/opt/stacks', {}), target=None):
    out = io.StringIO()
    own = target is None
    temp = tempfile.TemporaryDirectory() if own else None
    target = target or Path(temp.name) / 'private/config.toml'
    try:
        with patch.object(s.sys.stdin, 'isatty', return_value=True), patch.object(s, 'ensure_tools'), patch.object(s, '_require_clean_host'), \
             patch('static_ip.detect_system', return_value=system), patch('host_checks.memory_total', return_value=memory), patch('host_checks.dynamic_memory', return_value=False), \
             patch.object(s, 'detect', side_effect=lambda: deepcopy(found)), patch.object(host_storage, 'choose', return_value=storage), \
             patch('builtins.input', side_effect=answers) as asked, contextlib.redirect_stdout(out):
            cfg = s.setup(target)
        text = out.getvalue()
    finally:
        if own:
            temp.cleanup()
    return cfg, flat(text), asked.call_count


cfg, text, asked = run_wizard(['2', 'mylab.duckdns.org', '1', '1', '3', '4', '1'])
assert asked == 7, 'only the provider, the domain, the access from outside, the address, the notification channel, the extras and the service versions are asked'
assert cfg['images']['mode'] == 'verified' and 'Versions Verified versions' in text and 'Verified versions (recommended)' not in text.split('SUMMARY')[1]
assert 'Which versions of the services do you want to install?' in text and 'You cannot change this choice later' in text
assert cfg['network']['stable_ip'] == 'router' and cfg['notifications']['channel'] == 'both'
assert cfg['meta']['format_version'] == s.FORMAT_VERSION and 'restore' not in cfg and 'email' not in cfg['domain']
for part in ('EXISTING BACKUP', 'Restore from', 'Start a new installation', "Email for Let's Encrypt"):
    assert part not in text, part
# V7: one sentence about the domain; T16: a question and one line per option; N2: what each channel needs.
assert 'You cannot change it after the installation' in text
assert 'How do you want to keep it?' in text and 'Reserve it in the router' in text
assert 'Where do you want to receive alerts and other messages?' in text
assert 'Outside your network it also needs Cloudflare or Tailscale' in text and 'It works everywhere' in text and 'ntfy and Telegram (recommended)' in text
# T15: the summary shows the labels of the menu. The NPM login goes to Vaultwarden and is not shown.
assert 'Notifications ntfy and Telegram' in text and 'both' not in text.split('SUMMARY')[1].split('HAVE READY')[0]
assert 'NPM login' not in text and 'Settings saved in ' in text.split('HAVE READY')[1]
assert 'Server address 192.0.2.20, reserved in the router' in text
# T14: the checklist follows the choices.
ready_list = text.split('HAVE READY')[1]
for part in ('Your DuckDNS and Tailscale accounts', 'the settings of your router', 'The Telegram app', 'Vaultwarden master password and the recovery key', 'A Samba share'):
    assert part in ready_list, part
cfg, text, asked = run_wizard(['2', 'mylab.duckdns.org', '1', '2', '', '2', '2', 'Slovenian, english', '2'])
assert cfg['extras'] == {'services': 'paperless', 'paperless_languages': 'slv,eng'} and 'Extras Paperless Paperless reads documents in Slovenian and English Versions' in text, text.split('SUMMARY')[1][:600]
assert 'Do you want any extras? You can enter more numbers, for example 1 2. You can add them later with: mlsk extra' in text and 'In which language are most of your documents? One language is best.' in text
assert 'PAPERLESS In which language are most of your documents?' in text, 'the question names its service'
assert cfg['network']['stable_ip'] == 'installer' and cfg['notifications']['channel'] == 'telegram' and cfg['images']['mode'] == 'latest'
ready_list = text.split('HAVE READY')[1]
assert 'The Telegram app' in ready_list and 'settings of your router' not in ready_list and 'ntfy' not in ready_list
assert 'Server address 192.0.2.20, set on this server' in text
assert 'of memory. With these extras' not in text, 'Paperless alone is fine with 4 GB'
cfg, text, asked = run_wizard(['2', 'mylab.duckdns.org', '1', '1', '1', '1 3', '1', '1'], memory=int(1.9 * 1024**3))
assert text.count('This server has 1.9 GiB of memory. With these extras, 4 GB or more is recommended. With less it gets slow when more people work at the same time.') == 2, 'after the choice and in the summary'
assert 'at least 2 GiB is recommended' not in text.split('SUMMARY')[1]
# Several extras, however the person separates the numbers.
for typed in ('1 3', '1,3', '1, 3', '3,1 ,'):
    cfg, text, asked = run_wizard(['2', 'mylab.duckdns.org', '1', '1', '1', typed, '1', '1'])
    assert 'URBACKUP Where should the backups of the computers go?' in text
    assert cfg['extras']['services'] == 'nextcloud,urbackup' and 'Extras Nextcloud, UrBackup UrBackup keeps the backups of the computers on the disk of this server Versions' in text, typed
# An interrupted setup shows every answer again that it does not ask for any more, the extras too.
with tempfile.TemporaryDirectory() as temp:
    target = Path(temp) / 'private/config.toml'
    try:
        run_wizard(['2', 'mylab.duckdns.org', '1', '1', '1', '1 3', '1', EOFError], target=target)
    except EOFError:
        pass
    assert not target.exists()
    cfg, text, asked = run_wizard(['1'], target=target)
    assert asked == 1 and cfg['extras']['services'] == 'nextcloud,urbackup'
    assert 'EXTRAS' in text and 'Saved choice Nextcloud, UrBackup' in text.split('SERVICE VERSIONS')[0], text
# Without a supported network system the question is not asked: only the router reservation is possible.
cfg, text, asked = run_wizard(['2', 'mylab.duckdns.org', '1', '1', '4', '1'], system='')
assert asked == 6 and cfg['network']['stable_ip'] == 'router' and 'melSanKel cannot set it, so it has to be reserved in your router' in text
# Memory (17.4) and disks (16.2) are repeated where the owner confirms.
cfg, text, _ = run_wizard(['2', 'mylab.duckdns.org', '1', '1', '1', '4', '1'], memory=int(1.5 * 1024**3))
assert 'at least 2 GiB is recommended' in text.split('SUMMARY')[1]
try:
    run_wizard(['2', 'mylab.duckdns.org', '1'], memory=512 * 1024**2)
except RuntimeError as error:
    assert 'at least 1 GiB' in str(error)
else:
    raise AssertionError('Below 1 GiB the setup must stop')
small = ('/mnt/melsankel/melSanKel', {'mountpoint': '/mnt/melsankel', 'fstype': 'pending', 'prepare_action': 'format',
                                      'format_device': '/dev/disk/by-id/usb-test-part1', 'expected_device': '/dev/sda1',
                                      'expected_fstype': 'vfat', 'expected_uuid': 'B4A0-4B25', 'expected_size': 32 * 1000**3})
cfg, text, _ = run_wizard(['2', 'mylab.duckdns.org', '1', '1', '1', '4', '1'], storage=small)
# No domain provider: a short name is enough, no account is asked for, and the router is needed for the DNS.
cfg, lan_text, asked = run_wizard(['3', 'Office', '2', '2', '', '1', '4', '1'])
assert cfg['domain'] == {'name': 'office.home.arpa', 'provider': 'lan'} and cfg['access'] == {'outside': 'none'}, cfg
assert 'Choose a short name for this server, for example office. Your services get addresses such as vault.office.home.arpa.' in lan_text
assert 'account' not in lan_text.split('SUMMARY')[1].split('Vaultwarden')[0] and 'Access to the settings of your router' in lan_text, lan_text

assert 'smaller than 64 GB' in text.split('SUMMARY')[1]

# The system disk: an SD card of any board, and a small disk, give a warning when it is chosen (16.2).
output = io.StringIO()
with patch.object(host_storage, 'describe', return_value={'size': 16 * 1000**3, 'kind': 'SD card', 'transport': '', 'source': '/dev/mmcblk0'}), \
     patch.object(host_storage, 'command', return_value=''), patch.object(host_storage, 'additional_disks', return_value=[]), \
     patch.object(host_storage, 'external_mounts', return_value=[]), contextlib.redirect_stdout(output):
    assert host_storage.choose('Orange Pi 5')[0] == '/opt/stacks'
assert 'SD cards are not recommended' in output.getvalue() and 'smaller than 64 GB' in output.getvalue()

# --- 4. After the settings: start, change, pause (R9); change only before the first change of the server -----------------
for answer, code in (('1', 0), ('2', 4), ('3', 3)):
    with patch('builtins.input', side_effect=['', answer]) as asked, contextlib.redirect_stdout(io.StringIO()):
        assert s.ready() == code and asked.call_count == 2, 'Enter alone only asks again (49)'
with patch('builtins.input', side_effect=EOFError), contextlib.redirect_stdout(io.StringIO()):
    assert s.ready() == 3
with tempfile.TemporaryDirectory() as temp:
    target = Path(temp) / 'private/config.toml'
    s.save(target, config)
    with patch.object(s, 'installation_started', return_value=True):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch('builtins.input', side_effect=AssertionError('nothing is asked')):
            assert s.reconfigure(target) == 1, 'Settings cannot change after the server was changed'
        assert 'only before the installation starts' in out.getvalue() and 'bash install.sh help remove' in out.getvalue()
        for exists in (True, False):  # the commands of mlsk are named only when they are there
            out = io.StringIO()
            mlsk = Path(temp) / 'mlsk'
            mlsk.touch() if exists else mlsk.unlink()
            with contextlib.redirect_stdout(out):
                s.answers_are_closed(mlsk)
            assert ('    mlsk config show       Limits of the checks, DNS servers' in out.getvalue()) is exists, out.getvalue()
    with patch.object(s, 'installation_started', return_value=False):
        with patch('builtins.input', side_effect=['1', 'other.duckdns.org']), contextlib.redirect_stdout(io.StringIO()):
            assert s.reconfigure(target) == 0
        assert s.load(target)['domain']['name'] == 'other.duckdns.org'
        with patch('builtins.input', side_effect=['4', '1']), contextlib.redirect_stdout(io.StringIO()):
            assert s.reconfigure(target) == 0
        assert s.load(target)['notifications']['channel'] == 'ntfy'
        with patch('static_ip.detect_system', return_value='netplan'), patch('builtins.input', side_effect=['3', '2', '']), \
             contextlib.redirect_stdout(io.StringIO()):
            assert s.reconfigure(target) == 0
        assert s.load(target)['network']['stable_ip'] == 'installer'
        with patch('builtins.input', side_effect=['6', '2']), contextlib.redirect_stdout(io.StringIO()):
            assert s.reconfigure(target) == 0
        assert s.load(target)['images']['mode'] == 'latest'
        with patch('builtins.input', side_effect=['8']), contextlib.redirect_stdout(io.StringIO()) as menu:
            assert s.reconfigure(target) == 0
        # The current value stands beside every setting, in the words and the order of the summary.
        address = s.load(target)['network']['host_ip']
        for row in ('[1] Domain: other.duckdns.org', '[2] From outside: Tailscale', f'[3] Server address: {address}, set on this server', '[4] Notifications: ntfy',
                    '[5] Extras: none', '[6] Versions: Latest versions', '[7] Answer all questions again', '[8] Nothing, go back'):
            assert '  ' + row + '\n' in menu.getvalue(), (row, menu.getvalue())
        with patch('builtins.input', side_effect=['7']), contextlib.redirect_stdout(io.StringIO()):
            assert s.reconfigure(target) == 5
        assert not target.exists()
install = (ROOT / 'install.sh').read_text()
assert 'start_menu' in install and 'change_settings' in install and 'settings)' in install
# "Answer all questions again" starts the setup at once, from the menu and from `bash install.sh settings`.
with tempfile.TemporaryDirectory() as temp:
    (Path(temp) / 'src').mkdir()
    (Path(temp) / 'src/setup_config.py').write_text('import sys\nsys.exit(5)\n')
    (Path(temp) / 'install.sh').write_text('echo "SETUP STARTED [$*]"\n')
    function = install[install.index('change_settings() {'):install.index('start_menu() {')]
    result = subprocess.run(['bash', '-c', f'set -eu\nROOT={temp}\n{function}\nchange_settings\necho NOT REACHED'], capture_output=True, text=True)
    assert result.returncode == 0 and result.stdout == 'SETUP STARTED []\n', result
assert '|guide|' not in install and 'install.sh guide' not in install      # T10: `guide` did only `continue`
assert 'bash install.sh settings' in install

# --- 5. One reboot block after a disk change (T17) ------------------------------------------------------------------------------------
output = io.StringIO()
with contextlib.redirect_stdout(output):
    s._reboot_block('EXTERNAL DISK · REBOOT REQUIRED', 'Reboot to check the mount.', 'operator', '192.0.2.20')
text = output.getvalue()
assert text.count('Run:') == 0 and 'Select the newly created disk' not in (ROOT / 'src/setup_config.py').read_text()
assert 'sudo reboot' in text and 'ssh operator@192.0.2.20' in text and text.rstrip().endswith('bash install.sh continue')
assert (ROOT / 'src/setup_config.py').read_text().count("print('  Run:')") == 0

# --- 6. The ten steps of the installation ------------------------------------------------------------------------------------------------
flow = (ROOT / 'scripts/continue.sh').read_text()
assert 'phase extras-started sudo mlsk internal extras-start' in flow, 'UrBackup makes a folder where only root may write (P16)'
positions = [flow.index(f'step_heading {n}') for n in range(1, 11)]
assert positions == sorted(positions), 'the steps must appear in order'
for removed in ('step_heading 11', 'vault-email', 'phone-guide', 'guide.sh'):
    assert removed not in flow, removed
assert 'ensure_sudo' in flow and 'reconnect_notice' in flow and 'reboot-notice' in flow
assert flow.index('phase vault-cli') < flow.index('step_heading 3'), 'the Bitwarden CLI is installed in step 2 (V1)'
assert flow.index('phase backup-ready') > flow.index('phase vault-connected'), 'backup right after the accounts (section 8)'
assert flow.index('phase vault-account sudo python3 "$ROOT/src/vault_account.py"') < flow.index('phase vault-signups-closed') < flow.index('phase vault-connected') < flow.index('phase telegram-connected')
assert 'vault signups open' not in flow
common = (ROOT / 'scripts/common.sh').read_text()
assert 'step_name' in common and 'is not finished yet' in common and 'Complete this step first: $1' not in common
vault_cli = (ROOT / 'scripts/vault-cli.sh').read_text()
assert 'requires core' not in vault_cli
route = (ROOT / 'scripts/tailscale-route.sh').read_text()
assert 'tailscale_step.py" settings' in route and 'Split DNS' not in route.replace('Split DNS follows in access-tailscale.sh', '')   # T1, C14
assert 'confirm_action' not in route      # the choice alone is not trusted: tests/test_tailscale_step.py
access = (ROOT / 'scripts/access-tailscale.sh').read_text()
assert access.index('tailscale.sh"') < access.index('tailscale_step.py" login') < access.index('tailscale-route.sh"') < access.index('split_dns.py"') and 'confirm_action' not in access
assert flow.index('phase vault-signups-closed') < flow.index('phase outside') < flow.index('phase backup-ready'), 'nobody can register when the services open to the outside; a share can be far away'
assert 'Restrict to domain' in (ROOT / 'src/split_dns.py').read_text()                          # the text: tests/test_split_dns_step.py
for name in ('phones.sh', 'tailscale-route.sh', 'dns-core.sh'):
    assert 'configure Split DNS' not in (ROOT / 'scripts' / name).read_text(), name          # I11: the instructions appear once
dns = (ROOT / 'scripts/dns-core.sh').read_text()
assert 'Preferred DNS' not in dns and 'flushdns' not in dns and 'Alternate DNS' not in dns   # T2, 25.3
assert 'confirm_action' not in dns
generate = (ROOT / 'scripts/generate.sh').read_text()
code = '\n'.join(l for l in generate.splitlines() if not l.lstrip().startswith('#'))
assert not re.search(r'for \w+ in \$\(', code), 'R7: a failing command substitution must stop the script'
assert 'app_slugs="$(' in generate and 'created_slugs="$(' in generate
# every `while read` loop must be fed a list: without input it waits for the keyboard
assert generate.count('while IFS= read -r name; do') == 2
assert generate.count('done <<<"$app_slugs"') == 1 and generate.count('done <<<"$created_slugs"') == 1

# R8: the sudo password is announced when the sudo timestamp has expired.
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    env = fixture(root)
    executable(root, 'sudo', f'echo "sudo $*" >>"{root}/calls"\n[[ "$1" == -n && -f "{root}/expired" ]] && exit 1\nexit 0\n')
    script = f'source "{REPO}/scripts/common.sh" "{root}"; ensure_sudo; echo reached'
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert 'Administrator access expired' not in result.stdout and 'reached' in result.stdout
    (root / 'expired').touch()
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert 'Administrator access expired' in result.stdout and 'reached' in result.stdout
    assert 'sudo -v' in (root / 'calls').read_text()
    # A step that was not finished is named for the owner, not by its internal name (T21).
    script = f'source "{REPO}/scripts/common.sh" "{root}"; has_completed() {{ return 1; }}; requires dns-core'
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and 'Step 3, "Start DNS and the proxy", is not finished yet' in result.stderr + result.stdout
    assert 'dns-core' not in (result.stderr + result.stdout).replace('requires dns-core', '')

# --- 7. Registration closes after the first account (R3, 11.4) ----------------------------------------------------------------------------
from cli import base as cli_base
from cli import main as cli_main
from cli import proxy as cli_proxy
import domain_address, plugins
letsencrypt = plugins.get('certificate_ways', 'letsencrypt')
from cli import vault as cli_vault
calls = []
with tempfile.TemporaryDirectory() as temp:
    cli_base.ROOT = Path(temp)
    (Path(temp) / 'vaultwarden').mkdir()
    env_file = Path(temp) / 'vaultwarden/.env'
    env_file.write_text('SIGNUPS_ALLOWED="true"\nINVITATIONS_ALLOWED="true"\n')
    # the timer of a real installation is never stopped (as root the command would do it)
    with patch.object(cli_base, 'compose', side_effect=lambda *a, **k: calls.append(a)), patch.object(cli_vault, '_timer'), \
            patch.object(cli_vault, '_vault_ready') as ready, contextlib.redirect_stdout(io.StringIO()) as shown:
        cli_vault.vault_signups_close()
    values = catalogue.read_env(env_file)
    assert values['SIGNUPS_ALLOWED'] == 'false' and values['INVITATIONS_ALLOWED'] == 'true'   # only registration is closed
    assert calls == [('vaultwarden', 'up', '-d', '--pull', 'never')] and ready.called
    with patch.object(cli_base, 'compose'), patch.object(cli_base, 'env_update'), contextlib.redirect_stderr(io.StringIO()):
        env_file.write_text('SIGNUPS_ALLOWED="true"\n')
        try:
            cli_vault.vault_signups_close()
        except SystemExit:
            pass
        else:
            raise AssertionError('A registration that stays open must stop the installation')
from _sources import catalogue_text
assert "'SIGNUPS_ALLOWED':'true'" in catalogue_text()   # open at first: the owner creates the account
help_text = __import__('_sources').labctl_text()
assert "choices=['connect', 'sync', 'signups', 'admin', 'push']" in help_text

# --- 8. The Let's Encrypt contact address (48.3) ---------------------------------------------------------------------------------------------
assert letsencrypt.contact_rejected('... urn:ietf:params:acme:error:invalidContact :: contact email has invalid domain ...')
assert letsencrypt.contact_rejected('Error creating new account :: invalid contact')
assert not letsencrypt.contact_rejected('Timeout during connect') and not letsencrypt.contact_rejected('')


class FakeClient:
    pass


account = []        # the e-mail of the NPM administrator account, in the order it was set


import plugins
patch.object(domain_address, 'look', lambda domain, *_a, **_k: (domain_address.OK, domain)).start()
patch.object(plugins.get('providers', 'duckdns'), 'set_address', lambda *_a, **_k: '').start()


def run_certificate(results, log, answers=()):
    requests = []

    account.clear()

    def fake_request(client, data):
        # This NPM answers HTTP 400 "must NOT have additional properties" to these keys.
        assert not {'letsencrypt_email', 'letsencrypt_agree'} & set(data['meta']), data['meta']
        requests.append(len(requests))
        return results[len(requests) - 1]
    output = io.StringIO()
    with patch.object(cli_proxy, 'Npm', return_value=FakeClient()) as npm, patch.object(cli_proxy, 'existing_wildcard', return_value=None), \
         patch.object(letsencrypt, '_request_certificate', side_effect=fake_request), patch.object(letsencrypt, '_certificate_log', return_value=log), \
         patch('builtins.input', return_value='2'), patch.object(letsencrypt, '_set_account_email', side_effect=lambda c, e: account.append(e)), \
         patch.object(letsencrypt, 'ask', side_effect=['secret-token', *answers]) as asked, contextlib.redirect_stdout(output):
        npm.return_value.authenticate = lambda: None
        cli_base.WILDCARD = '*.test-lab.duckdns.org'
        catalogue.configure(config)
        try:
            cli_proxy.domain_cert()
            failed = False
        except cli_proxy.interaction.Paused:
            failed = True
    return requests, failed, flat(output.getvalue()), asked


requests, failed, text, asked = run_certificate([True], '')
assert len(requests) == 1 and not failed and account == []
assert 'mlsk-admin@test-lab.duckdns.org' not in text, 'the address is a matter of the owner only when it is refused'
requests, failed, text, asked = run_certificate([False, True], 'acme error invalidContact', ['real@example.org'])
assert len(requests) == 2 and not failed
assert account == ['real@example.org', 'mlsk-admin@test-lab.duckdns.org'], account   # the account address is put back
assert 'did not accept the address mlsk-admin@test-lab.duckdns.org' in text and 'not saved by melSanKel' in text
requests, failed, text, asked = run_certificate([False], 'connection timed out')
assert len(requests) == 1 and failed and account == [], 'a failure that is not the address must not ask for another address'
requests, failed, text, asked = run_certificate([False, False, False], 'invalidContact', ['a@example.org', 'b@example.org'])
assert len(requests) == 3 and failed and account == ['a@example.org', 'b@example.org', 'mlsk-admin@test-lab.duckdns.org']

# --- 9. The status shows steps, not phases (R11, T21) ----------------------------------------------------------------------------------------------
import install_status as st
assert len(st.step_phases('ntfy')) == 10 == len(st.STEP_NAMES)
assert 'ntfy-started' in st.step_phases('ntfy')[5] and 'ntfy-started' not in st.step_phases('telegram')[5]
assert 'telegram-connected' in st.step_phases('both')[6] and 'telegram-connected' not in st.step_phases('ntfy')[6]
assert 'phone-guide' not in sum(st.step_phases('both'), []) and 'vault-email' not in sum(st.step_phases('both'), [])
rows = st.summary('ntfy', exists=lambda p: p in ('outside', 'preflight'), done=lambda p: p in ('preflight', 'system', 'vault-cli', 'images', 'stable-ip'))
states = {number: state for number, _, state in rows}
assert states[1] == 'DONE' and states[2] == 'DONE' and states[3] == 'PENDING'
assert states[4] == 'DONE' and states[8] == 'STALE'  # access from outside was finished for other settings
rows = st.summary('ntfy', exists=lambda p: False, done=lambda p: p == 'vault-account')
assert {n: v for n, _, v in rows}[7] == 'IN PROGRESS'
lines = st.render(st.summary('ntfy', exists=lambda p: p == 'generate', done=lambda p: False))
assert len(lines) == 10 and lines[2].endswith('the settings changed, it runs again') and lines[0].endswith('next'), lines
shell = (ROOT / 'scripts/common.sh').read_text()
for phase_name in sum(st.step_phases('both'), []):                       # every phase of the status has a step in the shell
    if phase_name in ('preflight',):
        continue
    assert phase_name in shell, phase_name

# --- 10. Telegram upgrades the channel (what step 10 shows: test_final_summary.py) ---------------------------------------------
import notifications
with tempfile.TemporaryDirectory() as temp:
    path = Path(temp) / 'private/config.toml'
    saved = sample_config(); saved['notifications'] = {'channel': 'ntfy'}
    s.save(path, saved)
    with patch.dict(os.environ, {'MLSK_CONFIG': str(path)}), contextlib.redirect_stdout(io.StringIO()):
        notifications.enable_telegram_channel()
        assert s.load(path)['notifications']['channel'] == 'both'
        notifications.enable_telegram_channel()          # already both: nothing changes
        assert s.load(path)['notifications']['channel'] == 'both'
    import phase_state
    assert phase_state._configuration_digest(saved) == phase_state._configuration_digest({**saved, 'notifications': {'channel': 'both'}})

print('FLOW RESTRUCTURE TEST OK: ten steps, derived e-mail, format version, wizard, registration, certificate contact, status, checklist')

# --- 11. Selftest: the format version and the server address ----------------------------------------------------------------
import selftest
def context(cfg, ip_output='', code=0):
    return selftest.Context(cfg, tempfile.mkdtemp(), run=lambda args, timeout=20: (code, ip_output))
good = selftest.configuration_check(context(deepcopy(config) | {'meta': {'format_version': s.FORMAT_VERSION}}))
assert good.status == selftest.PASS
bad = selftest.configuration_check(context({k: v for k, v in config.items() if k != 'meta'}))
assert bad.status == selftest.FAIL and 'bash install.sh uninstall' in bad.detail
addresses = '2: eth0    inet 192.0.2.20/24 brd 192.0.2.255 scope global eth0\n'
cfg_net = deepcopy(config); cfg_net['network']['host_ip'] = '192.0.2.20'; cfg_net['network']['stable_ip'] = 'router'
assert selftest.network_check(context(cfg_net, addresses)).status == selftest.PASS
moved = selftest.network_check(context(cfg_net, '2: eth0    inet 192.0.2.77/24 scope global eth0\n'))
assert moved.status == selftest.FAIL and 'reservation in your router' in moved.detail
assert selftest.network_check(context(cfg_net, '', 127)).status == selftest.SKIPPED
assert selftest.network_check(context({**cfg_net, 'network': {**cfg_net['network'], 'host_ip': '192.0.2.2'}}, addresses)).status == selftest.FAIL  # 192.0.2.2/ is not 192.0.2.20/

# mlsk help and install.sh help
import io as _io
buffer = _io.StringIO()
with contextlib.redirect_stdout(buffer):
    cli_main.help_all()
assert 'mlsk vault signups close' in buffer.getvalue()
assert 'bash install.sh settings' in install and 'bash install.sh status' in install and 'bash install.sh guide' not in install

print('FLOW RESTRUCTURE TEST OK (selftest, help)')

# --- 12. What NPM answered to a refused certificate request is kept without the token ------------------------------------------------
class RefusingClient:
    def request(self, path, data=None, method=None, content_type=None, timeout=40):
        if data is None:
            return []                          # no certificate exists
        error = RuntimeError('NPM API /nginx/certificates HTTP 400')
        error.detail = 'data/meta/letsencrypt_email must match format "email" dns_duckdns_token=SECRET-TOKEN-VALUE'
        raise error
output = io.StringIO()
payload = {'meta': {'dns_provider_credentials': 'dns_duckdns_token=SECRET-TOKEN-VALUE\n'}}
with contextlib.redirect_stdout(output):
    assert letsencrypt._request_certificate(RefusingClient(), payload) is False
shown = output.getvalue()
assert shown == '' or 'NPM' not in shown, 'the reason is said once, below the failure (tests/test_domain_cert.py)'
assert 'HTTP 400' in letsencrypt.API_ERROR and 'must match format' in letsencrypt.API_ERROR
assert 'SECRET-TOKEN-VALUE' not in shown and 'SECRET-TOKEN-VALUE' not in letsencrypt.API_ERROR
assert letsencrypt.contact_rejected('invalidContact ' + letsencrypt.API_ERROR) and cli_proxy._api_message(io.BytesIO(b'{"error":{"message":"bad  thing"}}')) == 'bad  thing'
assert cli_proxy._api_message(io.BytesIO(b'not json')) == ''

print('FLOW RESTRUCTURE TEST OK (certificate error visible)')
