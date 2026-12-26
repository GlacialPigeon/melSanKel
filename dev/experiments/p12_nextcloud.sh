#!/usr/bin/env bash
# P12: the real files of melSanKel for Nextcloud: start, shared folders, the rights of the groups, mail, an upgrade that fails, one that works, the copy.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq restic rclone age python3-yaml >/dev/null
trap 'code=$?; [ $code = 0 ] || { for name in mlsk-nextcloud mlsk-nextcloud-cron mlsk-nextcloud-db; do echo "== $name"; docker logs --tail 40 $name 2>&1; done; docker ps -a; }; exit $code' EXIT
docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
docker run -d --name mail --network mlsk_lab --network-alias mailpit axllent/mailpit >/dev/null
sudo env "PATH=$PATH" python3 "$root/dev/experiments/p12_nextcloud.py"
