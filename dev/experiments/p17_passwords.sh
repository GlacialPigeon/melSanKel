#!/usr/bin/env bash
# P17: a new password for every service that somebody of IT may manage (`mlsk password change`), with the real containers.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq restic rclone age python3-yaml >/dev/null
trap 'code=$?; [ $code = 0 ] || { for name in pihole beszel uptime-kuma autokuma urbackup nginx-proxy-manager wud; do echo "== $name"; docker logs --tail 25 mlsk-$name; done; docker ps -a; } 2>&1; exit $code' EXIT
docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
sudo env "PATH=$PATH" MLSK_CONFIG=/root/.config/melsankel/config.toml python3 "$root/dev/experiments/p17_passwords.py"
