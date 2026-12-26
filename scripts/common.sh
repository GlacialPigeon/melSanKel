#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="${1:?Missing project root directory}"
source "$ROOT/scripts/terminal.sh"
export MLSK_ROOT="$ROOT"
STATE_DIR="/var/lib/melsankel-status"
CONFIG_CMD=(python3 "$ROOT/src/setup_config.py")

cfg() { "${CONFIG_CMD[@]}" get "$1"; }
LAB_DIR="$(cfg paths.stacks_dir)"
journal() { python3 "$ROOT/src/change_journal.py" "$@"; }
need_root() {
  [[ "$EUID" -eq 0 ]] || die 'This step must be run with sudo.'
  local expected
  expected="$(cfg system.username)" || return 1
  [[ "${SUDO_USER:-}" == "$expected" ]] || die "Run this step with sudo from the regular account: $expected"
}
need_user() {
  [[ "$EUID" -ne 0 ]] || die 'This step must be run without sudo.'
  local expected
  expected="$(cfg system.username)" || return 1
  [[ "$(id -un)" == "$expected" ]] || die 'Current user does not match saved configuration.'
}
complete() { python3 "$ROOT/src/phase_state.py" mark "$1"; }
mark_step() { ensure_sudo; sudo python3 "$ROOT/src/phase_state.py" mark "$1"; }
has_completed() { python3 "$ROOT/src/phase_state.py" check "$1" >/dev/null 2>&1; }
finished_phases() { python3 "$ROOT/src/phase_state.py" finished; }
# The steps the owner sees (section 8). Internal phase names stay in the log only (T21).
MLSK_STEP_COUNT=10
step_number() {
  case "$1" in
    preflight) echo 1 ;;
    system|vault-cli|images) echo 2 ;;
    generate|dns-core) echo 3 ;;
    stable-ip) echo 4 ;;
    domain-cert) echo 5 ;;
    core|monitoring|ntfy-started|ntfy-initialized|kuma-connected|wud-started|beszel-started|extras-started|homepage-started) echo 6 ;;
    vault-account|vault-signups-closed|telegram-connected|ntfy-ready|wud-connected|kuma-channels|vault-connected) echo 7 ;;
    outside|tailscale|tailscale-route) echo 8 ;;
    backup-ready|first-backup|backup-timer|watch-timer) echo 9 ;;
    core-complete) echo 10 ;;
    *) echo 0 ;;
  esac
}
step_name() {
  case "$1" in
    1) echo 'Check this server' ;;
    2) echo 'Install the system' ;;
    3) echo 'Start DNS and the proxy' ;;
    4) echo 'Keep the server address' ;;
    5) echo 'Set up your domain' ;;
    6) echo 'Start the core services' ;;
    7) echo 'Create your accounts' ;;
    8) echo 'Connect from outside' ;;
    9) echo 'Set up backups' ;;
    10) echo 'Finish' ;;
    *) echo "$1" ;;
  esac
}
# Step N/10: Name, then an optional dim line (what it needs, how long it takes).
step_heading() {
  section "Step $1/$MLSK_STEP_COUNT: $(step_name "$1")"
  [[ -z "${2:-}" ]] || { note "$2"; msg ''; }
}
requires() {
  local number
  has_completed "$1" && return 0
  number="$(step_number "$1")"
  die_with "Step $number, \"$(step_name "$number")\", is not finished yet, so this step cannot run." \
    'Continue the installation from the last finished step:' 'bash install.sh continue'
}
# A fresh sudo password prompt is explained, not sprung on the owner (R8): the sudo
# timestamp expires while the owner is busy with a manual step or the certificate.
ensure_sudo() {
  if sudo -n -v >/dev/null 2>&1; then return 0; fi
  msg '  Administrator access expired while you were away. Enter the password of your account to continue.'
  sudo -v
  after_prompt
}
# A numbered choice has no default (49): Enter alone only shows the prompt again.
# `read_choice MAXIMUM [FUNCTION]`: the function answers the end of the input; without one the installation is paused.
read_choice() {
  local maximum="$1" value
  printf "\n"
  while true; do
    if ! read -r -p "  Choice: " value; then
      if [[ -n "${2:-}" ]]; then printf '\n'; "$2"; return 3; fi
      msg 'Installation paused. Resume with:'
      printf '\n'
      command_block 'bash install.sh continue'
      return 3
    fi
    [[ -n "${value//[[:space:]]/}" ]] || continue
    MLSK_CHOICE="${value//[[:space:]]/}"
    if [[ "$MLSK_CHOICE" =~ ^[1-9]$ ]] && ((MLSK_CHOICE>=1 && MLSK_CHOICE<=maximum)); then return 0; fi
    if ((maximum==2)); then printf '  Choose 1 or 2.\n'; else printf '  Choose a listed number.\n'; fi
  done
}
# One installation step: progress on screen, raw output in install-details.log,
# one event in install-events.jsonl (src/steps.py). On failure it prints the
# last lines of output and where to read the rest; the caller prints "Resume"
# once, so the block is never shown twice. `--done TEXT` before the label is the
# line of a finished step; without it the label is put in the past tense. `--hidden`
# leaves no line when the step succeeded: it is a part of another one.
run_step() {
  local label options=()
  while [[ "$1" == --* ]]; do
    case "$1" in
      --done) options+=(--done "$2"); shift 2 ;;
      --hidden) options+=(--hidden); shift ;;
      *) return 2 ;;
    esac
  done
  label="$1"
  shift
  python3 "$ROOT/src/steps.py" run --root "$ROOT" \
    --phase "${MLSK_PHASE:-$(basename -- "${BASH_SOURCE[-1]}" .sh)}" --label "$label" ${options[@]+"${options[@]}"} -- "$@"
}
# An apt run that installs packages: what it added and which packages it only marked as manual are written to the
# journal, so the removal takes back exactly that (U2, R16).
apt_install_step() {
  journal apt-before
  run_step "$@"
  journal apt-after
}
check_host() {
  "${CONFIG_CMD[@]}" verify >/dev/null
}


confirm_action() {
  python3 "$ROOT/src/interaction.py" "$1" "${2:-Settings are ready, continue}"
}
