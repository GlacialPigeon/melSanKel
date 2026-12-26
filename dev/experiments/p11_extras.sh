#!/usr/bin/env bash
# P11: the real files of melSanKel for Paperless and the folder for scanners: start, sign-in, a scan of a group, the backup of the changes, a restore.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq restic rclone age smbclient imagemagick fonts-dejavu-core python3-yaml >/dev/null
trap 'code=$?; [ $code = 0 ] || for name in mlsk-paperless mlsk-scanner; do echo "== $name"; docker logs --tail 40 $name 2>&1 | grep -v fontTools; done; docker ps -a; exit $code' EXIT
docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
sudo env "PATH=$PATH" python3 "$root/dev/experiments/p11_extras.py"
