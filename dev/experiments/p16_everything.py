"""See p16_everything.sh. Only what a person can do is done here: commands, answers and a browser."""
import os
import re
import subprocess
import time

from virtual_server import SECRET, USER, WORK, Server, say

DOMAIN = 'office.home.arpa'
ANSWERS = f'''version: 1
provider: lan
domain: {DOMAIN}
access: none
stable_ip: router
extras: nextcloud, paperless, urbackup
urbackup_place: server
paperless_languages: English
channel: ntfy
images: verified
storage: system
start: yes
'''
key = None
os.environ.update(BW_URL='https://vault.' + DOMAIN, BW_CA=str(WORK / 'authority.crt'), MAIL_URL='http://127.0.0.1:1')


def recovery_key(screen):
    global key
    found = SECRET.findall(screen)
    if found:
        key = found[-1]
    return key


ana = None


def account(_screen):
    """The browser of the owner: the certificate of this server, then an account in Vaultwarden."""
    global ana
    subprocess.run(['curl', '-fsSo', os.environ['BW_CA'], 'http://127.0.0.1:8080/certificate.crt'], check=True)
    from bitwarden_browser import Person
    ana = Person('ana@example.com', 'Ana Example')
    ana.register()
    say('>>>>> the owner has an account in Vaultwarden')
    return '1'


subprocess.run(['sudo', 'tee', '-a', '/etc/hosts'], input=''.join(f'127.0.0.1 {name}.{DOMAIN}\n' for name in ('vault', 'nextcloud', 'paperless', 'mail')), text=True, check=True, stdout=subprocess.DEVNULL)
RULES = [
    (r'(?s)create your account:.*Choice', account),
    (r'(?s)\[2\] I set it on every device', '2'),
    (r'Vaultwarden email', lambda _: ana.email),
    (r'Master password', lambda _: ana.password),
    (r'Enter the key to confirm', recovery_key),
    (r'\[default: |\(Enter = ', ''),
]
server = Server('first')
subprocess.run(['scp', '-q', '-i', str(WORK / 'key'), '-P', '2222', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null', '-o', 'LogLevel=ERROR', str(WORK / 'melsankel.bundle'), USER + '@127.0.0.1:'], check=True)


def clone():
    server.run('sudo apt-get update -q >/dev/null 2>&1; sudo apt-get install -yq git >/dev/null 2>&1; git clone -q melsankel.bundle melSanKel && cd melSanKel && git checkout -q ' + (WORK / 'head').read_text().strip())


clone()
server.run(f"cat > answers.yaml <<'END'\n{ANSWERS}END")
started = time.monotonic()
screen = server.typed('cd melSanKel && bash install.sh --answers ~/answers.yaml', RULES)
for _ in range(6):
    if 'INSTALLATION COMPLETE' in screen or server.code not in (0, 255, None):
        break
    if re.search(r'sudo reboot', screen[-1500:]):
        server.reboot()
    screen = server.typed('cd melSanKel && bash install.sh --answers ~/answers.yaml continue', RULES)
assert 'INSTALLATION COMPLETE' in screen
say(f'OK    installed with everything, {(time.monotonic() - started) / 60:.0f} min')
