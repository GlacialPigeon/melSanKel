#!/usr/bin/env bash
# A new device from a backup (src/restore_install.py): only what a backup cannot hold is installed or asked for.
set -Eeuo pipefail
ROOT="${1:?}"
cd "$ROOT"
source "$ROOT/scripts/terminal.sh"
if ! python3 "$ROOT/src/restore_install.py" active; then
  python3 "$ROOT/src/restore_install.py" prepare ${2+"$2"} || exit $?
fi
source "$ROOT/scripts/common.sh"
source "$ROOT/scripts/packages.sh"
trap 'code=$?; resume_install_err; exit "$code"' ERR
# A question that was interrupted has already said how to resume (exit code 3).
trap 'code=$?; [[ "$code" != 3 ]] || exit 0; printf "\n  Restore interrupted.\n" >&2; resume_install_err; exit 130' INT
need_user
[[ -t 0 ]] || die 'Continue in an interactive SSH terminal: bash install.sh continue'
# run NAME COMMAND...: once; a finished part is not repeated after an interruption. Exit code 3 of a part is a pause.
run() {
  local name="$1" code=0
  shift
  has_completed "$name" && return 0
  ensure_sudo
  MLSK_PHASE="$name" "$@" || code=$?
  if [[ "$code" == 3 ]]; then exit 0; fi
  if [[ "$code" != 0 ]]; then resume_install_err; exit "$code"; fi
  mark_step "$name"
}
part() { section "Restore $1/5: $2"; note "$3"; msg ''; }
tailscale_running() {
  tailscale status --json 2>/dev/null | python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin).get("BackendState")=="Running" else 1)' >/dev/null 2>&1
}

check_host
channel="$(cfg notifications.channel)"
if ! has_completed system; then
  part 1 'Check this server' 'About 1 minute. Nothing on the server is changed.'
  ensure_sudo
  run preflight bash "$ROOT/scripts/preflight.sh" "$ROOT"
fi
if ! has_completed vault-cli; then
  part 2 'Install the system' 'About 5 to 10 minutes. You do not need to do anything.'
  package_plan
  run system sudo bash "$ROOT/scripts/system.sh" "$ROOT"
  run tailscale sudo bash "$ROOT/scripts/tailscale.sh" "$ROOT"
  run vault-cli sudo bash "$ROOT/scripts/vault-cli.sh" "$ROOT"
fi
if ! has_completed stable-ip; then
  part 3 'Connect the network' 'About 3 minutes. You sign in to Tailscale and change two settings in the browser.'
  if ! has_completed tailscale-route && ! tailscale_running; then
    msg '  First delete the old server in Tailscale Admin, otherwise two servers offer the same route:'
    _tf address 'https://login.tailscale.com/admin/machines'
    # Not a finished part: a device that was signed out again has to sign in again.
    ensure_sudo
    sudo python3 "$ROOT/src/tailscale_step.py" login || {
      code=$?
      if [[ "$code" == 3 ]]; then exit 0; fi
      resume_install_err
      exit "$code"
    }
    tailscale_running
  fi
  run tailscale-route sudo bash "$ROOT/scripts/tailscale-route.sh" "$ROOT"
  run stable-ip sudo python3 "$ROOT/src/static_ip.py" apply "$ROOT"
fi
if ! has_completed restored; then
  part 4 'Bring back the data' 'About 10 to 20 minutes. You do not need to do anything.'
  run generate sudo bash "$ROOT/scripts/generate.sh" "$ROOT"
  run restored sudo mlsk internal restore-install
fi
part 5 'Finish' 'About 2 minutes.'
# Everything the installation asks for step by step is in the backup, so its steps are done. The script writes the timer of the host checks.
while IFS= read -r name; do
  has_completed "$name" || mark_step "$name"
done < <(python3 "$ROOT/src/install_status.py" restored "$channel")
run watch-timer sudo bash "$ROOT/scripts/watch-timer.sh" "$ROOT"
mark_step core-complete
python3 "$ROOT/src/dns_upstream.py" repair "$ROOT" || true
python3 "$ROOT/src/restore_install.py" finish
trap - ERR
msg ''
msg '  This server has no backup of its own yet. Making one stops all services for a few minutes.'
msg ''
msg '  [1] Make a backup now (recommended)'
msg '  [2] Later'
read_choice 2 || MLSK_CHOICE=2
made=no-backup
if [[ "$MLSK_CHOICE" == 1 ]]; then
  ensure_sudo
  if sudo mlsk backup now; then made=backup; fi
fi
sudo mlsk selftest || true
python3 "$ROOT/src/restore_install.py" complete "$made"
