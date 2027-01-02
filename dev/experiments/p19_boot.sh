#!/usr/bin/env bash
# P19: the server is ready before its router (138): real Docker, Pi-hole, Nginx Proxy Manager and Uptime Kuma on an address that comes later.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq python3-yaml >/dev/null
trap 'code=$?; [ $code = 0 ] || { docker ps -a; sudo cat /opt/stacks/_lab/operations.log; sudo journalctl -u docker --no-pager -n 30; } 2>&1; exit $code' EXIT
sudo ip link add mlsk0 type dummy; sudo ip link set mlsk0 up; sudo ip addr add 10.99.0.1/24 dev mlsk0
docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
docker version --format 'Docker {{.Server.Version}}'
sudo env "PATH=$PATH" python3 "$root/dev/experiments/p19_boot.py"
