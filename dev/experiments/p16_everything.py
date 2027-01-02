"""See p16_everything.sh. Only what a person can do is done here: commands, answers and a browser."""
import json
import os
import re
import subprocess
import sys
import time
import traceback

from virtual_server import SECRET, SSH, USER, WORK, Server, say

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
    subprocess.run(['curl', '-fsSo', os.environ['BW_CA'], '-H', 'Host: 10.0.2.15', 'http://127.0.0.1:8080/certificate.crt'], check=True)
    from bitwarden_browser import Person
    ana = Person('ana@example.com', 'Ana Example')
    ana.register()
    say('>>>>> the owner has an account in Vaultwarden')
    return '1'


subprocess.run(['sudo', 'tee', '-a', '/etc/hosts'], input=''.join(f'127.0.0.1 {name}.{DOMAIN}\n' for name in ('vault', 'nextcloud', 'paperless', 'mail')), text=True, check=True, stdout=subprocess.DEVNULL)
RULES = [
    (r'(?s)Is the address reserved in your router\?.*Choice', '1'),
    (r'(?s)create your account:.*Choice', account),
    (r'(?s)\[2\] I set it on every device', '2'),
    (r'Vaultwarden email', lambda _: ana.email),
    (r'Master password', lambda _: ana.password),
    (r'Enter the key to confirm', recovery_key),
    (r'\[default: |\(Enter = ', ''),
]
RESTORE = [(r'(?i)type RESTORE', 'RESTORE'), (r'(?s)Where is the backup\?.*Choice', '3'), (r'(?i)backup file, or the folder', lambda _: server.run('ls -d ~/melSanKel_backups/*/').split()[0]),
           (r'(?s)Which backup do you want.*Choice', '1'), (r'(?i)recovery key', lambda _: key), *RULES]
known, bor = {}, {'Nextcloud': '', 'Paperless': ''}
server = Server('first')


def send():
    subprocess.run(['scp', '-q', '-i', str(WORK / 'key'), '-P', '2222', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null', '-o', 'LogLevel=ERROR', str(WORK / 'melsankel.bundle'), USER + '@127.0.0.1:'], check=True)


def clone():
    server.run('sudo apt-get update -q >/dev/null 2>&1; sudo apt-get install -yq git >/dev/null 2>&1; git clone -q melsankel.bundle melSanKel && cd melSanKel && git checkout -q ' + (WORK / 'head').read_text().strip())


send()
clone()
server.run(f"cat > answers.yaml <<'END'\n{ANSWERS}END")
started = time.monotonic()


def until(words, first, rules):
    """The command, and what it says when it stops: a new session, a restart, or `continue` after a download that failed."""
    screen = server.typed('cd melSanKel && ' + first, rules)
    for _ in range(6):
        if words in screen:
            break
        if 'sudo reboot' in screen[-1500:]:
            server.reboot()
        elif server.code:
            assert 'bash install.sh continue' in screen[-300:], 'it does not say how to go on'
            time.sleep(60)
        screen = server.typed('cd melSanKel && bash install.sh continue', rules)
    assert words in screen
    return screen


server.run('cd melSanKel && bash install.sh snapshot')
until('INSTALLATION COMPLETE', 'bash install.sh --answers ~/answers.yaml', RULES)
say('INFO  checks of Nextcloud: ' + server.run("docker exec -u 33 mlsk-nextcloud php occ setupchecks 2>&1 | grep -vE '✓|^\\s*$' || true")[-3000:])
say(f'OK    installed with everything, {(time.monotonic() - started) / 60:.0f} min')

# --- people ---------------------------------------------------------------------------------------------------------------------
PEOPLE = """version: 1
groups:
  accounting: {files: edit, documents: view, passwords: view}
people:
  - {name: Ana Example, email: ana@example.com, roles: [owner], groups: [accounting]}
  - {name: Bor Example, email: bor@example.com, roles: [user], groups: [accounting]}
"""


def app(name, path, user, password, method='GET', data=None, headers=()):
    """A request to a service, as from a device in the network."""
    import base64
    import ssl
    import urllib.error
    import urllib.request
    request = urllib.request.Request(f'https://{name}.{DOMAIN}{path}', data=data, method=method, headers={
        'Authorization': 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode(), 'OCS-APIRequest': 'true', 'Accept': 'application/json', **dict(headers)})
    try:
        with urllib.request.urlopen(request, timeout=90, context=ssl.create_default_context(cafile=os.environ['BW_CA'])) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def passwords():
    """What the owner sees in the vault: {(user, service): password}."""
    ana.bw('logout', ok=False)
    ana.session = None
    ana.sign_in()
    return {(item['login']['username'], item['name']): item['login']['password'] for item in json.loads(ana.bw('list', 'items')) if item.get('login') and item['name'] in ('Nextcloud', 'Paperless')}


def file(method='GET', data=None, name='accounting/invoice.txt', user='bor.example', password=None):
    return app('nextcloud', f'/remote.php/dav/files/{user}/{name}', user, password or bor['Nextcloud'], method, data)


def papers(password=None):
    status, body = app('paperless', '/api/documents/', 'bor.example', password or bor['Paperless'])
    return sorted(item['title'] for item in json.loads(body)['results']) if status == 200 else status


def people():
    global known, bor
    ana.organization('Company')
    server.run(f"cat > people.yaml <<'END'\n{PEOPLE}END")
    server.typed("VISUAL='cp /home/mia/people.yaml' mlsk people edit", RULES)
    server.typed('mlsk people apply', RULES)
    assert server.code == 0
    known = passwords()
    say('INFO  accounts: ' + str(sorted(known)))
    bor = {name: known['bor.example', name] for name in ('Nextcloud', 'Paperless')}

    assert file('PUT', b'first')[0] == 201
    server.run('sudo apt-get install -yq imagemagick fonts-dejavu-core >/dev/null 2>&1; convert -size 1240x1754 xc:white -font DejaVu-Sans -pointsize 44 -annotate +100+300 "Electricity invoice" /tmp/scan.pdf && mkdir -p /opt/stacks/paperless/consume/accounting && cp /tmp/scan.pdf /opt/stacks/paperless/consume/accounting/')
    for _ in range(60):
        if papers() == ['scan']:
            break
        time.sleep(3)
    assert papers() == ['scan'], papers()
    say('OK    Bor has a file in Nextcloud and a scan in Paperless')


def new_passwords():
    """The sign-in to Vaultwarden comes before the change (130). Once as the person, and once as root, as in `mlsk ssh remove`."""
    def now():
        return server.run('grep ^FTLCONF_webserver_api_password= /opt/stacks/pihole/.env').partition('=')[2].strip().strip('"\'')
    for command in ('mlsk password change pihole', 'sudo mlsk password change pihole'):
        before = now()
        screen = server.typed(command, RULES)
        places = [screen.find(words) for words in ('Sign in to Vaultwarden first, so that the new password can be saved there.', 'Pi-hole has a new password', 'Changed in Vaultwarden: Pi-hole')]
        assert server.code == 0 and -1 not in places and places == sorted(places), places
        assert now() != before
        ana.bw('logout', ok=False)
        ana.session = None
        ana.sign_in()
        assert now() in [item['login']['password'] for item in json.loads(ana.bw('list', 'items')) if item['name'] == 'Pi-hole' and item.get('login')]
    assert not server.run('ls /opt/stacks/*/.new-password 2>/dev/null; true').strip()
    say('OK    a new password is in Vaultwarden at once')


def backup():
    server.typed('sudo mlsk selftest', RULES)
    server.typed('sudo mlsk backup now', RULES)
    assert server.code == 0
    say(server.run('mlsk history; mlsk people history'))
    server.typed('mlsk handover', RULES)
    assert server.code == 0


# --- the server on one page, and the file with everything that was changed -------------------------------------------------------

# On the server: what is different since the snapshot and belongs to no package, but is not in the report. And whether a password is in it.
COMPARE = '''
import json, os, subprocess, sys
from pathlib import Path
sys.path.insert(0, 'src')
import snapshot
text = Path('/home/mia/melSanKel-changes.txt').read_text()
before, after = json.loads(Path('.snapshots/before.json').read_text()), snapshot.collect('mia', '/home/mia')
report = snapshot.compare(before, after, ['/home/mia/melSanKel_backups', os.getcwd()])
files = [line.split(' ')[0] for name in ('Files added', 'Files with another size') for line in report.get(name, [])]
files = [path for path in files if path.startswith(('/etc/', '/usr/local/', '/boot/')) and not os.path.isdir(path) and path not in text
         and subprocess.run(['dpkg', '-S', path], capture_output=True).returncode]
packages = [line.split(' ')[0] for line in report.get('Packages added', [])]
secrets = {value.strip().strip('"').strip("'") for file in Path('/opt/stacks').glob('*/.env') for line in file.read_text().splitlines()
           if any(word in line.partition('=')[0] for word in ('PASSWORD', 'SECRET', 'TOKEN', 'KEY')) for value in [line.partition('=')[2]] if len(value) > 11}
status = subprocess.run(['mlsk', 'status', '--json'], capture_output=True, text=True).stdout
print(json.dumps({'files': files, 'packages': [name for name in packages if name not in text], 'secrets': sum(value in text or value in status for value in secrets), 'looked': len(secrets),
                  'other': {name: lines[:40] for name, lines in report.items() if not name.startswith(('Files', 'Packages', 'Firewall', 'Network'))}}))
'''


def overview():
    server.run('sudo mlsk internal watch-run')
    screen = server.typed('mlsk status', RULES)
    assert server.code == 0 and 'are running' in screen and 'opened as test  never: sudo mlsk backup test' in screen, screen
    text = server.run('mlsk status --json')
    data = json.loads(text)
    assert all(service['state'] == 'running' for service in data['services']) and data['backup']['made'] and data['backup']['destinations'][0]['result'] == 'done', data
    assert not [name for name in (DOMAIN, 'office-server', 'example.com', '/opt/', 'mia', server.run('hostname -I').split()[0]) if name in text], text
    say('INFO  ' + ' '.join(text.split()))
    say(server.run('stat -c "%a %U %n" ~/melSanKel-changes.txt; cat ~/melSanKel-changes.txt'))
    assert server.run('stat -c "%a %U" ~/melSanKel-changes.txt').strip() == '600 mia'
    server.typed('sudo mlsk changes', RULES)
    assert server.code == 0
    found = json.loads(server.run("cd melSanKel && sudo python3 - <<'END'\n" + COMPARE + 'END').strip().splitlines()[-1])
    say('INFO  not in the report: ' + json.dumps(found, indent=1))
    assert found['secrets'] == 0 and found['looked'] > 5, 'no password in the report or in the data'
    say('OK    the state on one page, and the file with the changes')


# --- a restore on the same server, after somebody left ----------------------------------------------------------------------------


def same_server():
    file('PUT', b'changed after the backup')
    assert 'has no access any more' in server.typed('mlsk people remove "Bor Example"', RULES)
    assert file()[0] in (401, 503)
    screen = server.typed('sudo mlsk backup restore', RESTORE)
    assert server.code == 0 and 'Bor Example lost access after this backup was made' in ' '.join(screen.split()) and 'has access again' in screen and 'without these folders' not in screen
    assert file()[1] == b'first' and papers() == ['scan']
    say('OK    everything is as in the backup, and Bor is back')
    assert 'has no access any more' in server.typed('mlsk people remove "Bor Example"', RULES)
    assert file()[0] in (401, 503)
    server.typed('mlsk doctor', RULES)
    server.run('mlsk stop ntfy && mlsk start ntfy && sudo mlsk internal watch-run')
    texts = told('mlsk people history "Bor Example"')
    assert texts.count('lost access everywhere') == 2 and 'has access again, an older backup was restored' in texts, 'what happened after the backup is still there'
    texts = told('mlsk history')
    assert texts[:3] == ['melSanKel was installed', *['Pi-hole got a new password'] * 2] and texts[3].startswith('Everything was restored from ') and texts[4:] == ['ntfy was stopped', 'ntfy was started'], texts
    say(server.run('mlsk history; mlsk people history'))


# --- the backups on a disk of their own and on another device, then the disk is gone --------------------------------------------------


def allow(screen):
    """The owner of the other device allows the key of this server."""
    server.run(f"echo '{re.findall(r'ssh-ed25519 [A-Za-z0-9+/=]+', screen)[-1]}' | sudo -u nas tee /home/nas/.ssh/authorized_keys >/dev/null")
    return '1'


def without_the_disk():
    def prepare(screen):
        """The list names the empty disk and what is missing. It is prepared in another window, then the list is made again."""
        device = re.search(r'(/dev/vd\w) +4\.0 GiB +not formatted', screen[-3000:])[1]
        server.run(f'''sudo mkfs.ext4 -q -L copies {device} && sudo udevadm settle && sudo mkdir -p /mnt/server-backup
echo 'LABEL=copies /mnt/server-backup ext4 defaults,nofail 0 2' | sudo tee -a /etc/fstab >/dev/null
sudo systemctl daemon-reload && sudo mount /mnt/server-backup''')
        return re.findall(r'\[(\d)\] Check the disks again', screen)[-1]

    server.run('''sudo useradd -m nas && sudo -u nas mkdir -m 700 /home/nas/.ssh && sudo -u nas mkdir /home/nas/backups''')
    places = iter('134')
    server.typed('mlsk backup targets', [
        (r'(?s)BACKUP DESTINATIONS.*Choice', lambda _: next(places)), (r'(?s)Change the folder.*Choice', '2'), (r'(?s)Where on this server should its backups go.*Not ready.*Choice', prepare), (r'(?s)\[1\] /mnt/server-backup .*Choice', '1'),
        (r'Server', '10.0.2.15'), (r'Username', 'nas'), (r'Folder on that device', '/home/nas/backups'), (r'(?s)Allow this key.*Choice', allow),
        (r'(?i)recovery key', lambda _: key), *RULES])
    assert server.code == 0
    result = lambda: json.loads(server.run('sudo cat /opt/stacks/_lab/backup-result.json'))
    assert result()['targets'] == {'local': 'VERIFIED', 'sftp': 'VERIFIED'}, result()
    server.run('sudo umount /mnt/server-backup')
    screen = server.typed('sudo mlsk backup now', RULES)
    made = result()
    assert server.code and 'Local folder: its disk is not connected (/mnt/server-backup)' in screen and made['targets'] == {'local': 'FAILED', 'sftp': 'VERIFIED'}, made
    assert made['archive'] in server.run('sudo find /home/nas/backups -name "*.age"'), 'the other device has it'
    assert not server.run('sudo ls -A /mnt/server-backup; sudo find /opt/stacks/_lab/staging -name "melsankel-*"'), 'nothing is left on the disk of the server'
    say('OK    without the disk the other device still gets the backup')
    server.run('sudo mount /mnt/server-backup')
    server.typed('sudo mlsk backup now', RULES)
    assert server.code == 0 and set(result()['targets'].values()) == {'VERIFIED'}
    say('OK    with the disk everything is as before')


# --- an application whose Compose file is broken ----------------------------------------------------------------------------------


def broken_app():
    """It must not keep the whole server from being restored."""
    server.run('''mkdir -p ~/apps/blog
printf 'services:\\n  web:\\n    image: traefik/whoami:v1.11.0\\n' > ~/apps/blog/compose.yaml
printf 'name: Blog\\nservice: web\\nport: 80\\n' > ~/apps/blog/melsankel.yaml''')
    runs = lambda: server.run("docker ps --filter label=com.docker.compose.service=web --format '{{.Image}}'")
    server.typed('sudo mlsk app apply /home/mia/apps', RULES)
    assert server.code == 0 and 'whoami' in runs()
    server.typed('sudo mlsk backup now', RULES)
    assert server.code == 0
    newest = server.run('ls /mnt/server-backup/*/*full.tar.gz.age').split()[-1]
    server.run("echo 'services: [' | sudo tee /opt/stacks/blog/compose.yaml")
    screen = ' '.join(server.typed('sudo mlsk backup now', RULES).split())
    made = json.loads(server.run('sudo cat /opt/stacks/_lab/backup-result.json'))
    assert server.code == 0 and set(made['targets'].values()) == {'VERIFIED'} and made['left_out'] == {'blog': 'its Compose file is broken'}, made
    assert made['kept'] == [['blog', newest.rsplit('/', 1)[1]]] and 'Not in this backup: Blog, its Compose file is broken.' in screen and 'still has Blog and is kept.' in screen
    server.run('mlsk stop paperless && sudo mv /opt/stacks/paperless/compose.yaml /opt/stacks/paperless/away')
    server.typed('sudo mlsk backup now', RULES)
    made = json.loads(server.run('sudo cat /opt/stacks/_lab/backup-result.json'))
    assert server.code == 0 and sorted(made['left_out']) == ['blog', 'paperless'], made
    server.run('sudo mv /opt/stacks/paperless/away /opt/stacks/paperless/compose.yaml && mlsk start paperless')
    say('OK    a broken application does not stop the backup')
    screen = server.typed('sudo mlsk backup restore ' + newest, RESTORE)
    assert server.code == 0 and 'The data is restored and the core services are running' in screen and 'is not running' not in screen
    assert 'whoami' in runs() and 'whoami' in server.run('cat /opt/stacks/blog/compose.yaml')
    server.typed('sudo mlsk app remove blog --delete-data', [(r'Type Blog', 'Blog'), *RULES])
    assert server.code == 0
    say('OK    a broken application does not stop the restore')


# --- the removal ------------------------------------------------------------------------------------------------------------------


def told(command):
    """The sentences of a history, as a web page gets them."""
    data = json.loads(server.run(command + ' --json'))
    assert data['server']['domain'] == DOMAIN and all(entry['actor']['name'] == 'mia' for entry in data['entries']), data
    return [entry['text'] for entry in data['entries']]


def removal():
    subprocess.run('ssh ' + ' '.join(SSH) + ' "tar -C ~ -cf - melSanKel_backups" > /tmp/vm/backups.tar', shell=True, check=True)
    say('INFO  the backups: ' + subprocess.run(['du', '-h', '/tmp/vm/backups.tar'], capture_output=True, text=True).stdout.split()[0])
    say('INFO  volumes: ' + server.run('''docker volume ls --format '{{.Name}} {{.Labels}}'; docker ps -a --no-trunc --format '{{.Names}} {{.Mounts}}' | grep -E '[0-9a-f]{64}' '''))
    # A start can give the disks other names. Then the numbers of the devices in the records are not right any more; an older record has no time.
    server.run(r'''sudo sed -i -E 's/"device": [0-9]+/"device": 99999/; /nextcloud|_lab/s/"born": [0-9]+, //' /var/lib/melsankel/changes.jsonl; sudo grep -c '"device": 99999' /var/lib/melsankel/changes.jsonl''')
    screen = server.typed('cd melSanKel && bash install.sh uninstall', [(r'(?i)type the host name', 'office-server'), *RULES])
    say('INFO  left: ' + server.run('ls -la /opt/stacks 2>&1; command -v docker age restic node bw mlsk; ls /etc/systemd/system | grep -i melsankel; ls ~; true'))
    assert 'melSanKel IS REMOVED' in screen and 'This also deletes the files in Nextcloud, the documents in Paperless and the backups of the computers in UrBackup.' in ' '.join(screen.split())
    assert not server.run('ls -d /opt/stacks ~/melSanKel-changes.txt 2>/dev/null; true')
    assert '1 image that belongs to no service here: traefik/whoami:v1.11.0.' in ' '.join(screen.split()), 'only what the removed application has left'
    say('OK    removed with everything')


# --- a new server from the backup ---------------------------------------------------------------------------------------------------


def new_server():
    global server
    server = Server('second')
    subprocess.run('ssh ' + ' '.join(SSH) + ' "tar -C ~ -xf -" < /tmp/vm/backups.tar', shell=True, check=True)
    send()
    clone()
    # The same images for the second time on the same day: Docker Hub refuses that to the shared machines of GitHub, the copy at Google does not.
    # Docker reads the setting while it runs. Before its installation the folder must not be there.
    server.run('''sudo systemd-run --quiet --unit=copy-at-google sh -c 'until docker info >/dev/null 2>&1; do sleep 1; done; mkdir -p /etc/docker; echo "{\\"registry-mirrors\\": [\\"https://mirror.gcr.io\\"]}" > /etc/docker/daemon.json; systemctl reload docker' ''')
    screen = until('RESTORE COMPLETE', 'bash install.sh restore', RESTORE)
    assert 'is not running' not in screen and '0 failed' in screen
    assert file()[1] == b'first' and papers() == ['scan'], (file(), papers())
    assert passwords() == known
    texts = told('mlsk history')
    assert texts[0] == 'melSanKel was installed' and texts[-1].startswith('Everything was restored from '), texts
    assert 'account made in Vaultwarden, Nextcloud, Paperless' in told('mlsk people history "Bor Example"')
    server.typed('mlsk list', RULES)
    server.typed('mlsk status', RULES)
    say(server.run('cat ~/melSanKel-changes.txt'))
    server.typed('sudo mlsk selftest', RULES)
    say('OK    the new server has everything')


failed = []
for part in (people, new_passwords, backup, overview, same_server, without_the_disk, broken_app, removal, new_server):
    try:
        part()
    except Exception:  # the next part can still say something
        failed.append(part.__name__)
        traceback.print_exc()
        sys.stderr.flush()
say('FAILED: ' + ', '.join(failed) if failed else 'P16 OK')
raise SystemExit(bool(failed))
