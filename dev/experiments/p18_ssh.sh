#!/usr/bin/env bash
# P18: safe SSH (`mlsk ssh`) with the real SSH server, accounts, sudo and systemd of the machine.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq openssh-server sshpass python3-pexpect python3-yaml >/dev/null
trap 'code=$?; [ $code = 0 ] || { ls -l /etc/ssh/sshd_config.d; sudo sshd -T | grep -iE "^(permitroot|password|kbd|allow|authent)"; sudo journalctl --no-pager -n 60 _COMM=sshd _COMM=sshd-session _COMM=sudo; } 2>&1; exit $code' EXIT
sudo env MLSK_CONFIG= /usr/bin/python3 "$root/dev/experiments/p18_ssh.py"
