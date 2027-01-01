#!/usr/bin/env bash
# P17: a new password for every service that somebody of IT may manage (`mlsk password change`), with the real containers.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq restic rclone age python3-yaml >/dev/null
trap 'code=$?; [ $code = 0 ] || { for name in pihole beszel uptime-kuma autokuma urbackup nginx-proxy-manager wud; do echo "== $name"; docker logs --tail 25 mlsk-$name; done; docker ps -a; } 2>&1; exit $code' EXIT
# Docker Hub limits how much the shared machines of GitHub may download, so popular images come from the copy at Google.
[ -f /etc/docker/daemon.json ] || echo '{}' | sudo tee /etc/docker/daemon.json >/dev/null
sudo python3 - <<'PY'
import json
file = '/etc/docker/daemon.json'
settings = {**json.load(open(file)), 'registry-mirrors': ['https://mirror.gcr.io']}
json.dump(settings, open(file, 'w'))
PY
sudo systemctl restart docker
docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
sudo env "PATH=$PATH" MLSK_CONFIG=/root/.config/melsankel/config.toml python3 "$root/dev/experiments/p17_passwords.py"
