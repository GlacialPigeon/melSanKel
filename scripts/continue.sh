#!/usr/bin/env bash
# The installation in ten steps (section 8). Internal phases keep the state; the owner sees only "Step N/10".
set -Eeuo pipefail
ROOT="${1:?}"
cd "$ROOT"
source "$ROOT/scripts/common.sh"
source "$ROOT/scripts/packages.sh"
trap 'code=$?; resume_install_err; exit "$code"' ERR
# A question that was interrupted has already said how to resume (exit code 3).
trap 'code=$?; [[ "$code" != 3 ]] || exit 0; printf "\n  Installation interrupted.\n" >&2; resume_install_err; exit 130' INT
need_user
# The owner reserves the address in the router: chosen so, or because the router could give the same one to another device.
router_reservation() { [[ "$(cfg network.stable_ip)" == router || "$(cfg network.reserve)" == True ]]; }
# A restore on a new device that was interrupted goes on as a restore.
if python3 "$ROOT/src/restore_install.py" active; then exec bash "$ROOT/scripts/restore.sh" "$ROOT"; fi
if [[ ! -t 0 ]]; then
  msg 'Resume in an interactive SSH terminal:'
  command_block_at server 'bash install.sh continue'
  exit 0
fi
run_action() {
  local code
  # A sudo password prompt is announced, never a surprise in the middle of a step (R8).
  if [[ "${1:-}" == sudo ]]; then ensure_sudo; fi
  if "$@"; then return 0; else code=$?; fi
  if [[ "$code" -eq 3 ]]; then exit 0; fi
  if [[ "$code" -eq 7 ]]; then exit 0; fi  # the server moved to another address, so this SSH session is over
  if [[ "$code" -eq 4 ]]; then
    reconnect_notice
    exit 0
  fi
  # The reason, the command and how to continue are on the screen already (phase_state.py, EXPLAINED).
  if [[ "$code" -eq 6 ]]; then exit 2; fi
  resume_install_err
  exit "$code"
}
# One notice for a reboot or a new SSH session, with the commands and where each runs (T5, I9, T30).
reconnect_notice() {
  section 'Reconnect before the next step'
  if [[ "${1:-}" == reboot ]]; then
    # Updates, the access to Docker, the memory count of a Raspberry Pi: one restart does all of it, so no reason is listed.
    msg '  The server needs one restart to finish step 2.'
    msg ''
    command_block_at 'Restart the server:' 'sudo reboot'
    command_block_at 'Connect again when the server is back:' "ssh $(cfg system.username)@$(cfg network.host_ip)"
  else
    msg '  Log in again to finish step 2.'
    msg ''
    command_block_at 'Close this session:' 'exit'
    command_block_at 'Connect again:' "ssh $(cfg system.username)@$(cfg network.host_ip)"
  fi
  command_block_at 'After you log in, continue the installation:' "cd $(clone_folder) && bash install.sh continue"
}
# The folder of the clone as a person types it: ~/melSanKel.
clone_folder() {
  if [[ "$ROOT" == "$HOME"/* ]]; then printf '~/%q' "${ROOT#"$HOME"/}"; else printf '%q' "$ROOT"; fi
}
# Every question about a finished phase would start Python once more, and there are about fifty of them. So all the markers are
# read at once, and again after every phase that ran. When they cannot be read, the installation stops here.
FINISHED=''
read_finished() { FINISHED=" $(finished_phases) "; }
has_completed() { [[ "$FINISHED" == *" $1 "* ]]; }
finish_phase() { mark_step "$1"; read_finished; }
# 1 when the finished phases were looked at together at the start and nothing has run since.
verified=0
phase() {
  local name="$1" started quiet
  shift
  if has_completed "$name"; then
    [[ "$verified" == 0 ]] || return 0
    case "$name" in
      generate|dns-core|core|monitoring|ntfy-started|wud-started|beszel-started|extras-started|homepage-started|kuma-connected|domain-cert|vault-cli|backup-ready|first-backup|backup-timer|watch-timer)
        run_action sudo python3 "$ROOT/src/phase_state.py" verify-live "$name" ;;
    esac
  else
    started=$SECONDS
    verified=0
    MLSK_PHASE="$name" run_action "$@"
    finish_phase "$name"
    # Duration of the phase: recorded always, shown when it took a while (I20), but never when the time includes waiting
    # for the owner or when the one line of the phase has shown it already.
    quiet=()
    case "$name" in
      stable-ip|outside|domain-cert|vault-account|vault-signups-closed|vault-connected) quiet=(--quiet) ;;
      backup-ready|first-backup|backup-timer|watch-timer) quiet=(--quiet) ;;
      telegram-connected|ntfy-ready|wud-connected|kuma-channels) quiet=(--quiet) ;;
      vault-cli|images|generate|dns-core|core|monitoring|ntfy-started|ntfy-initialized|kuma-connected|wud-started|beszel-started|extras-started|homepage-started) quiet=(--quiet) ;;
    esac
    [[ -n "${PHASE_QUIET:-}" ]] || python3 "$ROOT/src/steps.py" phase-done --root "$ROOT" --phase "$name" --seconds "$((SECONDS - started))" ${quiet[@]+"${quiet[@]}"}
  fi
}
confirmation() {
  local name="$1"; shift
  PHASE_QUIET=1 phase "$name" confirm_action "$@"
}
# True when at least one of the phases is not finished: the step heading is shown only then.
pending_any() {
  local name
  for name in "$@"; do has_completed "$name" || return 0; done
  return 1
}

# An address of the owner's choice comes first: everything after this uses the address of the server.
if [[ -n "$(cfg network.move_to)" ]]; then
  run_action sudo python3 "$ROOT/src/server_address.py" move "$ROOT" "${SSH_CONNECTION:-}"
fi
check_host
section 'melSanKel - INSTALLATION'
read_finished
run_action bash "$ROOT/scripts/permissions.sh" "$ROOT" --quiet
if ! has_completed first-backup; then
  run_action sudo python3 "$ROOT/src/phase_state.py" suspend-timers
fi
run_action python3 "$ROOT/src/installer_storage.py" check
domain="$(cfg domain.name)"
channel="$(cfg notifications.channel)"
outside="$(cfg access.outside)"

# --- Step 1: everything that can stop the installation is checked before any change.
if ! has_completed system; then
  step_heading 1 'About 1 minute. Nothing on the server is changed.'
  run_action bash "$ROOT/scripts/preflight.sh" "$ROOT"
  finish_phase preflight
  sudo python3 "$ROOT/src/host_guard.py"
fi

# --- Step 2: packages, Docker, Bitwarden CLI. Runs without the owner.
step2_ran=0
if pending_any system vault-cli images; then
  step_heading 2 'About 5 to 20 minutes, depending on your internet connection. You do not need to do anything.'
  step2_started=$SECONDS
  package_plan
  if ! has_completed system; then
    run_action sudo bash "$ROOT/scripts/system.sh" "$ROOT"
    read_finished
  fi
  sudo python3 "$ROOT/src/host_guard.py"
  phase vault-cli sudo bash "$ROOT/scripts/vault-cli.sh" "$ROOT"
  phase images sudo bash "$ROOT/scripts/images.sh" "$ROOT"
  step2_ran=1
  ok "The system is installed ($(_tf duration "$((SECONDS - step2_started))"))"
fi
sudo python3 "$ROOT/src/host_guard.py"
if ! id -nG | tr ' ' '\n' | grep -qx docker || ! docker info >/dev/null 2>&1 || \
   { [[ -f /run/reboot-required ]] && ! has_completed reboot-notice; }; then
  # One notice: a reboot when the system asks for it, otherwise a new SSH session (T5, I9).
  if [[ -f /run/reboot-required ]] && ! has_completed reboot-notice; then
    reconnect_notice reboot
    finish_phase reboot-notice
  else
    reconnect_notice
  fi
  exit 0
fi
if [[ "$step2_ran" == 1 ]]; then
  msg ''
  needed='5, 7'
  ! router_reservation || needed='4, 5, 7'
  [[ "$outside" == none ]] || needed+=', 8'
  ok "The automatic part is done. From here on I need you: steps $needed and 9 ask for your input."
fi
if [[ -f "$LAB_DIR/_lab/backup-resume.json" ]]; then run_action sudo mlsk internal backup-recover; fi
# A continued installation: one look at everything that is finished. Right after step 2 there is nothing to look at yet.
if [[ "$step2_ran" == 0 ]]; then
  run_action sudo python3 "$ROOT/src/phase_state.py" verify-finished
  verified=1
fi

# --- Step 3: configuration, Pi-hole and NPM, automatic DNS check.
if pending_any generate dns-core; then
  step_heading 3 'About 1 minute. You do not need to do anything.'
  phase generate sudo bash "$ROOT/scripts/generate.sh" "$ROOT"
  phase dns-core sudo bash "$ROOT/scripts/dns-core.sh" "$ROOT"
fi

# --- Step 4: an address that never changes.
if pending_any stable-ip; then
  if router_reservation; then
    step_heading 4 'About 2 minutes. You reserve the server address in your router.'
  else
    step_heading 4 'About 1 minute. You do not need to do anything.'
  fi
fi
phase stable-ip sudo python3 "$ROOT/src/static_ip.py" apply "$ROOT"

# --- Step 5: the domain leads to this server, then the HTTPS certificate.
if pending_any domain-cert; then
  step_heading 5 "$(cfg domain.step_note)"
fi
phase domain-cert bash "$ROOT/scripts/domain-cert.sh" "$ROOT"

# --- Step 6: the core services start without the owner.
step6_ran=0
step6=(core monitoring kuma-connected wud-started beszel-started extras-started homepage-started)
if [[ "$channel" != telegram ]]; then step6+=(ntfy-started ntfy-initialized); fi
if pending_any "${step6[@]}"; then
  # The optional services take longer than all others together: measured with two processor cores and 4 GB of memory.
  minutes=3
  [[ -z "$(cfg extras.services)" ]] || minutes=5
  step_heading 6 "About $minutes minutes, longer on a small device. You do not need to do anything."
  msg '  Passwords for the services are created automatically. Step 7 saves them in Vaultwarden.'
  msg ''
  # One list: every command below adds the name of its service.
  msg '  Starting services ...'
  export MLSK_SERVICE_LIST=1
  step6_ran=1
fi
phase core sudo bash "$ROOT/scripts/core.sh" "$ROOT"
phase monitoring bash "$ROOT/scripts/monitoring.sh" "$ROOT"
if [[ "$channel" != telegram ]]; then
  phase ntfy-started mlsk start ntfy
  phase ntfy-initialized mlsk internal ntfy-init
fi
# The Uptime Kuma account is created here, with a random password that goes to Vaultwarden in step 7 (K4).
phase kuma-connected mlsk kuma-setup
phase wud-started mlsk start wud
# Beszel: the hub, then the account, the system and the agent, all without a manual step (B2).
phase beszel-started mlsk internal beszel-setup
# The extras of the owner, or nothing. With sudo, because the folder for the backups of the computers is beside those of the services or on a disk.
phase extras-started sudo mlsk internal extras-start
# Homepage last: it lists the services that now exist.
phase homepage-started mlsk start homepage
unset MLSK_SERVICE_LIST
if [[ "$step6_ran" == 1 ]]; then mlsk core-summary; fi

# --- Step 7: the Vaultwarden account and the logins of the services in it, then the alerts.
step7=(vault-account vault-signups-closed vault-connected wud-connected kuma-channels)
if [[ "$channel" != ntfy ]]; then step7+=(telegram-connected); fi
if [[ "$channel" != telegram ]]; then step7+=(ntfy-ready); fi
if pending_any "${step7[@]}"; then
  if [[ "$channel" == ntfy ]]; then
    step_heading 7 'About 5 minutes. You create your Vaultwarden account.'
  else
    step_heading 7 'About 10 minutes. You create your Vaultwarden account and connect Telegram.'
  fi
fi
phase vault-account sudo python3 "$ROOT/src/vault_account.py" "$LAB_DIR" "$domain"
phase vault-signups-closed mlsk vault signups close
phase vault-connected mlsk vault connect
if [[ "$channel" != ntfy ]]; then phase telegram-connected mlsk telegram setup; fi
if [[ "$channel" != telegram ]]; then phase ntfy-ready mlsk internal ntfy-ready; fi
phase wud-connected mlsk internal wud-setup
phase kuma-channels mlsk kuma-channels

# --- Step 8: access from outside. After the accounts: nobody can register any more. Before the backups: a share can be far away.
if pending_any outside; then
  if [[ "$outside" == none ]]; then
    step_heading 8
    msg '  You chose only this network. You can add access from outside later with: mlsk access'
  else
    step_heading 8 "$(python3 "$ROOT/src/access.py")"
  fi
fi
phase outside bash "$ROOT/scripts/access.sh" "$ROOT"

# --- Step 9: backups.
if pending_any backup-ready first-backup backup-timer watch-timer; then
  step_heading 9 'About 10 minutes. You choose where the backups go and save the recovery key.'
fi
# Destinations first, then the recovery key (10.2). Without a destination the backup steps are skipped on purpose.
backup_phase() {
  if [[ "$(python3 "$ROOT/src/backup_manager.py" count)" -gt 0 ]]; then
    ensure_sudo
    "$@"
  fi
}
phase backup-ready python3 "$ROOT/src/backup_manager.py" setup
# No marker or timer activation after a partial backup or failed service restart.
phase first-backup backup_phase sudo mlsk backup now
phase backup-timer backup_phase sudo bash "$ROOT/scripts/backup-timer.sh" "$ROOT"
phase watch-timer sudo bash "$ROOT/scripts/watch-timer.sh" "$ROOT"

# --- Step 10: the summary and the optional checklist.
step_heading 10
run_action sudo mlsk internal changes-write
run_action python3 "$ROOT/src/final_summary.py"
mark_step core-complete

# --- Your own applications (--apps DIR): after the core. A failing application does not stop the others.
if [[ -n "${MLSK_APPS_DIR:-}" ]]; then
  msg ''
  msg "Installing the applications of $MLSK_APPS_DIR"
  ensure_sudo
  if ! sudo mlsk app apply "$MLSK_APPS_DIR"; then
    msg "  Some applications are not installed. Fix them, then run: sudo mlsk app apply $MLSK_APPS_DIR"
  fi
fi
