#!/usr/bin/env bash
# P16: the real installation with everything on, in a virtual Debian 13: install, people, backup, restore, removal, and a new server from the backup.
# Needs KVM, so it runs only on AMD64.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
if [ "$(uname -m)" != x86_64 ]; then echo 'SKIP  no KVM on this runner'; exit 0; fi
sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL /usr/local/.ghcup
df -h / | tail -1
sudo apt-get update -q >/dev/null; sudo apt-get install -yq qemu-system-x86 qemu-utils cloud-image-utils python3-pexpect python3-cryptography >/dev/null
sudo npm install --global --silent @bitwarden/cli
export NODE_EXTRA_CA_CERTS=/tmp/vm/authority.crt
work=/tmp/vm; mkdir -p "$work"; cd "$work"
curl -fsSLo base.qcow2 https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2
ssh-keygen -q -t ed25519 -N '' -f key
git -C "$root" bundle create "$work/melsankel.bundle" HEAD 2>/dev/null
git -C "$root" rev-parse HEAD > head
trap 'sudo pkill -F /tmp/vm/pid 2>/dev/null || true' EXIT
python3 "$root/dev/experiments/p16_everything.py"
