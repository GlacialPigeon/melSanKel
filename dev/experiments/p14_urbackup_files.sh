#!/usr/bin/env bash
# P14: the real files of melSanKel for UrBackup on a disk of its own: start, a computer through `mlsk computer`, a disk that is away, a restart.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq python3-yaml >/dev/null
trap 'code=$?; [ $code = 0 ] || { docker logs --tail 40 mlsk-urbackup; docker logs --tail 40 pc; docker ps -a; } 2>&1; exit $code' EXIT
docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
truncate -s 3G /tmp/disk.img; mkfs.ext4 -q /tmp/disk.img; sudo mkdir -p /mnt/backup; sudo mount -o loop /tmp/disk.img /mnt/backup
sudo env "PATH=$PATH" python3 "$root/dev/experiments/p14_urbackup_files.py"
