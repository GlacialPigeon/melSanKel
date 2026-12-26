#!/usr/bin/env python3
"""Supported systems, derivatives, architectures, package sources and signing keys (R13, R5, R15, 10.3, 11.3)."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import os_support as o

# --- 1. The one list -------------------------------------------------------------------------------------------------
data = o.releases()
assert data['releases'] == {'debian': {'13': {'codename': 'trixie', 'name': 'Debian 13'}},
                            'ubuntu': {'26.04': {'codename': 'resolute', 'name': 'Ubuntu 26.04 LTS'}}}
assert o.supported_text() == 'Debian 13 and Ubuntu 26.04 LTS on ARM64 and AMD64'

# --- 2. Classification: listed releases, derivatives, unknown releases, other families -------------------------------
supported = o.classify({'ID': 'debian', 'VERSION_ID': '13', 'VERSION_CODENAME': 'trixie', 'PRETTY_NAME': 'Debian GNU/Linux 13 (trixie)'})
assert supported == {'status': 'supported', 'family': 'debian', 'codename': 'trixie', 'label': 'Debian GNU/Linux 13 (trixie)'}
ubuntu = o.classify({'ID': 'ubuntu', 'VERSION_ID': '26.04', 'VERSION_CODENAME': 'resolute'})
assert ubuntu['status'] == 'supported' and ubuntu['family'] == 'ubuntu' and ubuntu['codename'] == 'resolute'
# Raspberry Pi OS, Armbian and Ubuntu derivatives are judged by their base (11.3).
pi = o.classify({'ID': 'raspbian', 'ID_LIKE': 'debian', 'VERSION_ID': '13', 'VERSION_CODENAME': 'trixie'})
assert pi['status'] == 'derivative' and pi['family'] == 'debian' and pi['codename'] == 'trixie'
mint = o.classify({'ID': 'linuxmint', 'ID_LIKE': 'ubuntu debian', 'VERSION_ID': '23', 'VERSION_CODENAME': 'zara', 'UBUNTU_CODENAME': 'resolute'})
assert mint['status'] == 'derivative' and mint['family'] == 'ubuntu' and mint['codename'] == 'resolute'
# A release that is not listed works only after a confirmation; its codename picks the package sources.
old = o.classify({'ID': 'debian', 'VERSION_ID': '12', 'VERSION_CODENAME': 'bookworm'})
assert old['status'] == 'untested' and old['family'] == 'debian' and old['codename'] == 'bookworm'
noble = o.classify({'ID': 'ubuntu', 'VERSION_ID': '24.04', 'VERSION_CODENAME': 'noble'})
assert noble['status'] == 'untested' and noble['codename'] == 'noble'
assert 'not on the list of tested systems' in o.untested_warning(noble) and 'noble' in o.untested_warning(noble)
for release in ({'ID': 'fedora', 'VERSION_ID': '42'}, {'ID': 'arch'}, {'ID': 'alpine', 'ID_LIKE': 'busybox'}, {}):
    assert o.classify(release)['status'] == 'unsupported', release
nameless = o.classify({'ID': 'debian', 'VERSION_ID': 'unstable'})
assert nameless['status'] == 'unsupported' and 'release name is not known' in nameless['reason']
assert o.classify({'ID': 'debian', 'VERSION_ID': '12', 'VERSION_CODENAME': 'bad name;rm'})['status'] == 'unsupported'

# --- 3. Architecture of the processor and of the installed system (10.3) ---------------------------------------------
good = {'ID': 'debian', 'VERSION_ID': '13'}
for machine, userland in (('aarch64', 'arm64'), ('x86_64', 'amd64')):
    assert o.assess(good, machine, userland)['status'] == 'supported'
armhf = o.assess(good, 'aarch64', 'armhf')           # 64-bit kernel, 32-bit Raspberry Pi OS
assert armhf['status'] == 'unsupported' and 'installed system is armhf' in armhf['reason'] and 'on armhf' in armhf['found']
assert o.assess(good, 'armv7l', 'armhf')['status'] == 'unsupported'
assert o.assess(good, 'i686', 'i386')['status'] == 'unsupported'
assert o.assess(good, 'x86_64', '')['status'] == 'unsupported'
message = o.refusal(armhf)
assert message.endswith('melSanKel supports Debian 13 and Ubuntu 26.04 LTS on ARM64 and AMD64. Nothing was changed.'), message

# --- 4. /etc/os-release is parsed, not sourced ---------------------------------------------------------------------------
parsed = o.parse('# comment\nID=ubuntu\nPRETTY_NAME="Ubuntu 26.04 LTS"\nVERSION_ID=\'26.04\'\n\nbroken line\n')
assert parsed == {'ID': 'ubuntu', 'PRETTY_NAME': 'Ubuntu 26.04 LTS', 'VERSION_ID': '26.04'}
assert o.read('/nonexistent/os-release') == {}

# --- 5. Signing keys are pinned (R5) and read without touching the home folder (R15) ------------------------------------
keys = json.loads((ROOT / 'src/apt_keys.json').read_text())
assert set(keys) >= {'docker', 'tailscale', 'nodesource'}
for name in ('docker', 'tailscale', 'nodesource'):
    assert len(keys[name]['fingerprint']) == 40 and keys[name]['fingerprint'] == keys[name]['fingerprint'].upper(), name
assert o.fingerprint('docker') == '9DC858229FC7DD38854AE2D88D81803C0EBFCD88'
# The long ids that apt reports as NO_PUBKEY are the last 16 characters of the fingerprints.
assert o.fingerprint('tailscale').endswith('458CA832957F5868') and o.fingerprint('nodesource').endswith('2F59B5F99B1BE0B4')
if shutil.which('gpg'):
    with tempfile.TemporaryDirectory(prefix='melsankel-key-test-') as temp:
        home = Path(temp) / 'home'
        gnupg = Path(temp) / 'gnupg'
        gnupg.mkdir(mode=0o700)
        env = {'HOME': str(home), 'GNUPGHOME': str(gnupg), 'PATH': '/usr/bin:/bin'}
        subprocess.run(['gpg', '--batch', '--passphrase', '', '--quick-generate-key', 'test <test@example.org>', 'ed25519', 'sign', '1d'],
                       env=env, capture_output=True, check=True)
        public = Path(temp) / 'test.asc'
        public.write_bytes(subprocess.run(['gpg', '--armor', '--export', 'test@example.org'], env=env, capture_output=True, check=True).stdout)
        found = o.key_fingerprints(str(public))
        assert len(found) == 1 and len(found[0]) == 40
        assert not o.key_matches('docker', str(public)), 'a key with another fingerprint must be refused'
        original = o.fingerprint
        o.fingerprint = lambda name: found[0]
        try:
            assert o.key_matches('docker', str(public))
        finally:
            o.fingerprint = original
        assert not home.exists(), 'reading a key must not create ~/.gnupg (R15)'
        assert o.key_fingerprints(str(Path(temp) / 'missing.asc')) == []

# --- 6. The scripts use it ---------------------------------------------------------------------------------------------------
system = (ROOT / 'scripts/system.sh').read_text()
assert 'os_support.py" check' in system and 'verify-key docker' in system and 'gpg --show-keys --with-colons' not in system
assert 'linux/$os_family/gpg' in system and 'linux/$os_family\nSuites: $os_codename' in system
assert 'linux/debian' not in system and 'trixie' not in system and 'uname -m' not in system
tailscale = (ROOT / 'scripts/tailscale.sh').read_text()
assert 'stable/$os_family/$os_codename.noarmor.gpg' in tailscale and 'verify-key tailscale' in tailscale and 'trixie' not in tailscale
assert tailscale.index('verify-key tailscale') < tailscale.index('install -m 0644 "$tmpkey"'), 'the key is checked before it is installed'
node = (ROOT / 'scripts/vault-cli.sh').read_text()
assert 'verify-key nodesource' in node and '--homedir "$gpg_home"' in node
assert node.index('verify-key nodesource') < node.index('--dearmor')
for script in ('system.sh', 'tailscale.sh', 'vault-cli.sh'):
    assert subprocess.run(['bash', '-n', str(ROOT / 'scripts' / script)]).returncode == 0
for text in ('Debian 13 on ARM64', 'Raspberry Pi'):
    assert text not in system and text not in tailscale and text not in node, text

# --- 7. selftest area System ---------------------------------------------------------------------------------------------
import tempfile as _tempfile
from unittest.mock import patch
import selftest
from _sample_config import sample_config
ctx = selftest.Context(sample_config(), Path(_tempfile.mkdtemp()))
for release, machine, userland, status, word in (
        ({'ID': 'debian', 'VERSION_ID': '13', 'PRETTY_NAME': 'Debian GNU/Linux 13 (trixie)'}, 'aarch64', 'arm64', selftest.PASS, 'supported'),
        ({'ID': 'raspbian', 'ID_LIKE': 'debian', 'VERSION_ID': '13', 'VERSION_CODENAME': 'trixie'}, 'aarch64', 'arm64', selftest.PASS, 'based on a supported release'),
        ({'ID': 'fedora', 'VERSION_ID': '42'}, 'x86_64', 'amd64', selftest.FAIL, 'melSanKel supports'),
        ({'ID': 'debian', 'VERSION_ID': '13'}, 'aarch64', 'armhf', selftest.FAIL, 'installed system is armhf')):
    with patch.object(o, 'current', return_value=o.assess(release, machine, userland)):
        result = selftest.system_check(ctx)
    assert result.status == status and word in result.detail, (release, result)
with patch.object(o, 'current', return_value=o.assess({'ID': 'debian', 'VERSION_ID': '14', 'VERSION_CODENAME': 'forky'}, 'aarch64', 'arm64')):
    result = selftest.system_check(ctx)
assert result.status == selftest.FAIL and 'changed from trixie to forky' in result.detail
with patch.object(o, 'current', return_value=o.assess({'ID': 'debian', 'VERSION_ID': '13', 'VERSION_CODENAME': 'trixie'}, 'aarch64', 'arm64')):
    assert selftest.system_check(selftest.Context({**sample_config(), 'system': {**sample_config()['system'], 'os_codename': 'trixie'}}, ctx.stacks)).status == selftest.PASS

# --- 8. CLI ----------------------------------------------------------------------------------------------------------------------
out = subprocess.run([sys.executable, str(ROOT / 'src/os_support.py'), 'fingerprint', 'docker'], capture_output=True, text=True)
assert out.returncode == 0 and out.stdout.strip() == '9DC858229FC7DD38854AE2D88D81803C0EBFCD88'
assert subprocess.run([sys.executable, str(ROOT / 'src/os_support.py'), 'nothing'], capture_output=True).returncode == 2
print('OS SUPPORT TEST OK: supported list, derivatives, unlisted releases, 32-bit userland, pinned keys, no ~/.gnupg and package sources from the system')
