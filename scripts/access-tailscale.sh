#!/usr/bin/env bash
# Access from outside with Tailscale (src/access_ways/tailscale.py): the package, the sign-in and the approved /32 route.
# Every part that is finished is skipped, so this also goes on after an interruption.
source "${1:?}/scripts/common.sh"
need_user
tailscale_running() {
  tailscale status --json 2>/dev/null | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin).get("BackendState")=="Running" else 1)' >/dev/null 2>&1
}
ensure_sudo
has_completed tailscale || sudo bash "$ROOT/scripts/tailscale.sh" "$ROOT"
if ! tailscale_running; then
  if [[ "${2:-}" == restore ]]; then
    msg '  First delete the old server in Tailscale Admin, otherwise two servers offer the same route:'
    _tf address 'https://login.tailscale.com/admin/machines'
  fi
  ensure_sudo
  sudo python3 "$ROOT/src/tailscale_step.py" login
  tailscale_running
fi
ensure_sudo
has_completed tailscale-route || sudo bash "$ROOT/scripts/tailscale-route.sh" "$ROOT"
# The domain leads to this server for every device, also away from home. Only when it does not, Split DNS does it. A restored server
# has the same address, so its entry is right already.
[[ "${2:-}" == restore ]] || python3 "$ROOT/src/split_dns.py" "$(cfg domain.name)" "$(cfg network.host_ip)"
