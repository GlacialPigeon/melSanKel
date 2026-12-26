#!/usr/bin/env bash
# Step 3: Tailscale login (done by continue.sh) and the approved /32 route to this server.
source "${1:?}/scripts/common.sh"
need_root
requires tailscale
check_host
if ! tailscale status --json | python3 -c 'import sys,json; sys.exit(0 if json.load(sys.stdin).get("BackendState")=="Running" else 1)';then
  fail 'Complete Tailscale login first:'
  command_block_err 'sudo tailscale up --accept-dns=false'
  exit 1
fi
ip="$(cfg network.host_ip)"
host="$(cfg system.hostname)"
# tailscale set replaces the advertised route set; do not erase foreign routes.
# The preferences output is read locally and never printed or copied to Git.
route_check=0
routes="$(tailscale debug prefs | python3 -c '
import json,sys
wanted=sys.argv[1]
try:
    current=json.load(sys.stdin).get("AdvertiseRoutes") or []
except (ValueError,TypeError):
    raise SystemExit(2)
if current not in ([],[wanted]):
    print(", ".join(str(route) for route in current))
    raise SystemExit(3)
' "$ip/32")" || route_check=$?
if [[ "$route_check" -eq 3 ]]; then
  die_with "Tailscale already advertises other routes ($routes). melSanKel only advertises $ip/32 and does not replace routes it did not set. Nothing was changed." \
    'If you do not need those routes, clear them, then resume:' \
    'sudo tailscale set --advertise-routes='
elif [[ "$route_check" -ne 0 ]]; then
  die_with 'The Tailscale settings could not be read, so the advertised routes cannot be checked. Nothing was changed.' \
    'Check that Tailscale answers, then resume:' \
    'sudo tailscale status'
fi
# No general LAN advertising, and only changes the file if needed.
initial_forward="$(sysctl -n net.ipv4.ip_forward)"
journal ip-forward "$initial_forward"
journal file-before /etc/sysctl.d/90-melsankel-routing.conf
printf 'net.ipv4.ip_forward=1\n' >/etc/sysctl.d/90-melsankel-routing.conf
journal file-after /etc/sysctl.d/90-melsankel-routing.conf
sysctl -p /etc/sysctl.d/90-melsankel-routing.conf >/dev/null
journal ip-forward-applied "$initial_forward"
tailscale debug prefs | journal tailscale-prefs || true
tailscale set --accept-dns=false --advertise-routes="$ip/32"

# Only the route and the key are asked for here, and both are read back. Split DNS follows in step 5, phones come later (T1).
python3 "$ROOT/src/tailscale_step.py" settings "$host" "$ip"
complete tailscale-route
