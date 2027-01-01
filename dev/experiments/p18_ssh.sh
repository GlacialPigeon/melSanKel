#!/usr/bin/env bash
# P18: safe SSH (`mlsk ssh`) with the real SSH server, accounts, sudo and systemd of the machine, then the same in a virtual Debian 13.
# `here`: only on this machine. The virtual one needs KVM, so it runs only on AMD64.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
if [ "${1:-}" = here ]; then
  sudo apt-get update -q >/dev/null; sudo apt-get install -yq openssh-server sshpass python3-pexpect python3-yaml >/dev/null
  trap 'code=$?; [ $code = 0 ] || { ls -l /etc/ssh/sshd_config.d; sudo sshd -T | grep -iE "^(permitroot|password|kbd|allow|authent)"; sudo journalctl --no-pager -n 60 _COMM=sshd + _COMM=sshd-session + _COMM=sudo; } 2>&1; exit $code' EXIT
  . /etc/os-release; echo "===== $PRETTY_NAME, $(ssh -V 2>&1)"
  sudo env MLSK_CONFIG= /usr/bin/python3 "$root/dev/experiments/p18_ssh.py"
  exit
fi
bash "$0" here
if [ "$(uname -m)" != x86_64 ]; then echo 'SKIP  Debian 13: no KVM on this runner'; exit 0; fi
sudo apt-get install -yq qemu-system-x86 qemu-utils cloud-image-utils >/dev/null
work=/tmp/vm; mkdir -p "$work"
curl -fsSLo "$work/base.qcow2" https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2
ssh-keygen -q -t ed25519 -N '' -f "$work/key"
git -C "$root" archive -o "$work/code.tar" HEAD
trap 'sudo pkill -F /tmp/vm/pid 2>/dev/null || true' EXIT
cd "$root/dev/experiments"
/usr/bin/python3 - <<'PY'
import subprocess
from virtual_server import SSH, WORK, Server
server = Server('ssh')
with open(WORK / 'code.tar', 'rb') as code:
    server.run('mkdir code && tar -x -C code', stdin=code)
raise SystemExit(subprocess.run(['ssh', *SSH, 'bash code/dev/experiments/p18_ssh.sh here']).returncode)
PY
