"""A virtual Debian 13 and a person who types at it, for P16."""
import re
import subprocess
import time
from pathlib import Path

import pexpect

WORK, USER, NAME = Path('/tmp/vm'), 'mia', 'office-server'
ADDRESS, GATEWAY = '10.0.2.15', '10.0.2.2'
SSH = ['-i', str(WORK / 'key'), '-p', '2222', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null', '-o', 'LogLevel=ERROR', '-o', 'ConnectTimeout=5', f'{USER}@127.0.0.1']
PASSWORD = 'only-for-this-test'
SECRET = re.compile(r'AGE-SECRET-KEY-1[A-Z0-9]+')
ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')


def say(text):
    print(text, flush=True)


class Server:
    def __init__(self, disk):
        """A new server every time; the address in the network is always the same."""
        subprocess.run(['sudo', 'pkill', '-F', str(WORK / 'pid')], capture_output=True)
        time.sleep(2)
        for old in WORK.glob('disk-*.qcow2'):
            old.unlink()
        image, seed = WORK / f'disk-{disk}.qcow2', WORK / 'seed.img'
        subprocess.run(['qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'qcow2', '-b', 'base.qcow2', str(image), '80G'], cwd=WORK, check=True)
        empty = WORK / f'disk-{disk}-empty.qcow2'  # a second disk that nobody prepared yet
        subprocess.run(['qemu-img', 'create', '-q', '-f', 'qcow2', str(empty), '4G'], check=True)
        (WORK / 'user').write_text(f'''#cloud-config
hostname: {NAME}
users:
  - name: {USER}
    groups: sudo
    shell: /bin/bash
    lock_passwd: false
    plain_text_passwd: {PASSWORD}
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    ssh_authorized_keys: ["{(WORK / 'key.pub').read_text().strip()}"]
''')
        (WORK / 'meta').write_text(f'instance-id: {disk}\n')
        subprocess.run(['cloud-localds', str(seed), 'user', 'meta'], cwd=WORK, check=True)
        forwards = ','.join(f'hostfwd=tcp:127.0.0.1:{outside}-:{inside}' for outside, inside in ((2222, 22), (443, 443), (8080, 80)))
        subprocess.run(['sudo', 'qemu-system-x86_64', '-enable-kvm', '-cpu', 'host', '-smp', '4', '-m', '11G', '-display', 'none', '-serial', f'file:{WORK}/console', '-daemonize', '-pidfile', str(WORK / 'pid'),
                        '-drive', f'file={image},if=virtio,cache=unsafe,discard=unmap', '-drive', f'file={seed},if=virtio,format=raw', '-drive', f'file={empty},if=virtio,cache=unsafe', '-netdev', f'user,id=n,{forwards}', '-device', 'virtio-net-pci,netdev=n'], check=True)
        self.ready()

    def ready(self):
        for _ in range(60):
            if subprocess.run(['ssh', *SSH, 'cloud-init status --wait >/dev/null 2>&1; true'], capture_output=True).returncode == 0:
                return
            time.sleep(3)
        say(subprocess.run(['sudo', 'tail', '-c', '4000', str(WORK / 'console')], capture_output=True, text=True).stdout)
        raise RuntimeError('the virtual server does not answer')

    def run(self, command, ok=True, **options):
        done = subprocess.run(['ssh', *SSH, command], capture_output=True, text=True, **options)
        if ok and done.returncode:
            raise RuntimeError(f'{command}: {done.returncode}\n{done.stdout[-3000:]}{done.stderr[-3000:]}')
        return done.stdout

    def reboot(self):
        self.run('sudo systemctl reboot', ok=False)
        time.sleep(15)
        self.ready()

    def typed(self, command, rules, limit=3600, shown=True):
        """Runs `command` in a terminal. `rules`: (words on the screen, answer or function). What is not listed gets 1 when it is a choice.
        Returns the screen."""
        started, screen, seen = time.monotonic(), '', 0
        say(f'\n$ {command}')
        child = pexpect.spawn('ssh', ['-tt', *SSH, f'export NO_COLOR=1 TERM=dumb COLUMNS=100; stty cols 100 rows 50; {command}'], encoding='utf-8', codec_errors='replace', timeout=limit, dimensions=(50, 100))
        while True:
            at = child.expect([r'\n?[^\n]*: $', pexpect.EOF, pexpect.TIMEOUT], timeout=min(limit, 1500))
            screen += ANSI.sub('', child.before + (child.after if isinstance(child.after, str) else '')).replace('\r', '')
            part = screen[seen:]
            if at == 0:
                # More can follow at once; a question waits.
                more = child.expect([r'[\s\S]+', pexpect.EOF, pexpect.TIMEOUT], timeout=0.6)
                if more != 2:
                    screen += ANSI.sub('', child.before + (child.after if isinstance(child.after, str) else '')).replace('\r', '')
                    if not re.search(r': $', screen):
                        if more == 1:
                            at = 1
                        else:
                            continue
                part = screen[seen:]
            if shown:
                say(SECRET.sub('AGE-SECRET-KEY-1...', part).rstrip('\n'))
            seen = len(screen)
            if at == 1:
                child.close()
                self.code = child.exitstatus
                say(f'--- exit {self.code}, {time.monotonic() - started:.0f} s')
                return screen
            if at == 2:
                raise RuntimeError('nothing was asked for 25 minutes')
            question = part.rstrip().splitlines()[-1]
            context = part[-3000:]
            for words, answer in ((r'\[sudo\] password', PASSWORD), *rules):
                if re.search(words, context if words.startswith('(?s)') else question):
                    break
            else:
                if not question.strip().startswith('Choice'):
                    raise RuntimeError('no answer for: ' + question)
                answer = '1'
            answer = answer(screen) if callable(answer) else answer
            child.sendline(answer)
