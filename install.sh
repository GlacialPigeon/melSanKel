#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$ROOT/scripts/terminal.sh"
trap 'printf "\n  Interrupted. Installation has not started.\n" >&2; exit 130' INT

# Options of a prepared run (src/answers.py). They may stand anywhere on the line. The files are given
# to every step of the installation through the environment, as absolute paths.
rest=()
mode=''
while (($#)); do
  case "$1" in
    --answers|--secrets|--save-answers|--apps)
      [[ $# -ge 2 && "$2" != --* ]] || die "$1 needs a file or folder after it."
      given="$(realpath -m -- "$2")"
      case "$1" in
        --answers) export MLSK_ANSWERS="$given" ;;
        --secrets) export MLSK_SECRETS="$given" ;;
        --save-answers) export MLSK_SAVE_ANSWERS="$given" ;;
        --apps) export MLSK_APPS_DIR="$given" ;;
      esac
      shift 2 ;;
    --check|--plan) mode="$1"; shift ;;
    *) rest+=("$1"); shift ;;
  esac
done
set -- ${rest[@]+"${rest[@]}"}

# The help, laid out by src/terminal_format.py: a short page, and one page for every subject.
help_title() { printf '# %s\n' "$1"; }
help_row() { printf '%s\t%s\n' "$1" "$2"; }
HELP_TOPICS=(restore answers checks remove dev)
help_start() {
  help_title 'START'
  help_row 'bash install.sh' 'Installs melSanKel, or goes on where it stopped'
  [[ "${1:-}" != all ]] || help_row 'bash install.sh continue' 'Goes on with the installation'
  help_row 'bash install.sh status' 'Shows which steps are done'
  help_row 'bash install.sh settings' 'Changes your answers before the installation'
  help_title 'AFTER THE INSTALLATION'
  help_row 'bash install.sh phones' 'Connects your phones'
  help_row 'mlsk help' 'Commands for your services'
}
help_topic() {
  case "$1" in
    restore)
      help_title 'A NEW DEVICE FROM A BACKUP'
      help_row 'bash install.sh restore' 'Asks where the backup is and sets up this server from it'
      help_row 'bash install.sh restore FILE' 'The same with a file or folder that you name'
      help_row 'sudo mlsk backup restore [FILE]' 'Replaces the data of an installation that runs already' ;;
    answers)
      help_title 'PREPARED ANSWERS'
      help_row 'bash install.sh --answers FILE' 'Installs with the answers of a file (YAML)'
      help_row 'bash install.sh --secrets FILE' 'Passwords and tokens in a file of their own'
      help_row 'bash install.sh --apps DIR' 'Also installs your applications from a folder'
      help_row 'bash install.sh --check --answers FILE' 'Only checks the files'
      help_row 'bash install.sh --plan --answers FILE' 'Shows what would change, changes nothing'
      help_row 'bash install.sh --save-answers FILE' 'Writes the answers of this run, no secrets'
      [[ "${2:-}" == all ]] || printf '%s\n' '# EXAMPLE' \
        '  answers.yaml' '    version: 1' '    provider: duckdns' '    domain: mylab.duckdns.org' '    access: none' '    stable_ip: router' '    channel: both' '    images: latest' '' \
        '  secrets.yaml (only you may read it: chmod 600 secrets.yaml)' '    version: 1' '    domain_token: YOUR-TOKEN' '' \
        'What is not in the files is asked in the terminal.' \
        'Everything you can write in them (close with q):' '' '> less docs/answers.md' ;;
    checks)
      help_title 'CHECKS'
      help_row 'bash install.sh check' 'Saved settings, this server, sudo and Docker'
      help_row 'bash install.sh detect [--json]' 'What melSanKel sees on this server'
      help_row 'bash install.sh preflight' 'Whether this server is ready for the installation'
      help_row 'bash install.sh report' 'Saves a diagnostic report to share' ;;
    remove)
      help_title 'UNINSTALL, START OVER'
      help_row 'bash install.sh uninstall --dry-run' 'Shows what would be removed'
      help_row 'bash install.sh uninstall' 'Removes melSanKel and everything it installed'
      help_row 'bash install.sh reset' 'Clears what is left, for a new installation'
      printf '\n%s\n' 'Backups are never removed. Make one first: sudo mlsk backup now' ;;
    dev)
      help_title 'FOR DEVELOPERS'
      help_row 'bash install.sh refresh-cli' 'Copies the code of this folder to the installed mlsk'
      help_row 'bash install.sh pin-images [--write]' 'Reads versions and digests of the images'
      help_row 'bash install.sh test' 'Runs the syntax and regression tests'
      help_row 'bash install.sh release-check' 'Whether this folder is ready for a release'
      help_row 'bash install.sh release-notes [VERSION]' 'Prints the changes of a release'
      help_row 'bash install.sh snapshot' 'Saves the state of a server before the installation'
      help_row 'bash install.sh snapshot diff' 'Shows what is left after uninstall and reset' ;;
    *) return 1 ;;
  esac
}
help_text() {
  local topic
  case "${1:-}" in
    '')
      help_start
      help_title 'MORE'
      help_row 'bash install.sh help restore' 'A new device from a backup'
      help_row 'bash install.sh help answers' 'Installing with prepared answers'
      help_row 'bash install.sh help checks' 'Checks of this server, report'
      help_row 'bash install.sh help remove' 'Uninstall, start over'
      help_row 'bash install.sh help dev' 'For developers'
      help_row 'bash install.sh help all' 'Every command' ;;
    all)
      help_start all
      for topic in "${HELP_TOPICS[@]}"; do help_topic "$topic" all; done ;;
    *) help_topic "$1" ;;
  esac
}
help_msg() {
  local page
  page="$(help_text "$@")" || die "There is no help about '$1'. Topics: $(printf '%s, ' "${HELP_TOPICS[@]}")all."
  printf '%s\n' "$page" | _tf help
}

# Settings are saved; nothing on the server has changed yet (R9).
paused_message() {
  python3 -c 'import sys; sys.path.insert(0, sys.argv[1] + "/src"); from interaction import paused; paused(sys.argv[2] == "configured")' "$ROOT" "${1:-configured}"
}
# Ctrl+C at a question: the answers so far are saved, so it is a pause like every other.
pause_on_interrupt() {
  trap "trap '' INT; paused_message $1; exit 130" INT
}

change_settings() {
  local code=0
  python3 "$ROOT/src/setup_config.py" reconfigure || code=$?
  case "$code" in
    0) return 0 ;;
    3) paused_message; exit 0 ;;
    5) exec bash "$ROOT/install.sh" ;;  # the saved answers are removed: the questions start again at once
    *) exit "$code" ;;
  esac
}

start_menu() {
  local code
  while true; do
    code=0
    python3 "$ROOT/src/setup_config.py" ready || code=$?
    case "$code" in
      0) exec bash "$ROOT/scripts/continue.sh" "$ROOT" ;;
      4) change_settings ;;
      3) paused_message; exit 0 ;;
      *) exit "$code" ;;
    esac
  done
}

check_config_state() {
  python3 - "$ROOT" <<'PY'
import grp, os, pwd, shlex, sys
sys.path.insert(0,sys.argv[1]+'/src')
from setup_config import config_path
path=config_path()
try:
    exists=path.exists()
except PermissionError:
    user=pwd.getpwuid(os.getuid()).pw_name
    group=grp.getgrgid(os.getgid()).gr_name
    config_dir=path.parent.parent
    print('melSanKel cannot access its configuration directory:', config_dir, file=sys.stderr)
    from terminal_format import color
    print('Repair its ownership, then run '+color('bash install.sh','cyan')+' again:', file=sys.stderr)
    from terminal_format import command_block
    command_block('sudo chown '+shlex.quote(user+':'+group)+' '+shlex.quote(str(config_dir)), file=sys.stderr)
    sys.exit(2)
sys.exit(0 if exists else 1)
PY
}

if [[ -n "$mode" ]]; then
  [[ -z "${1:-}" ]] || die "$mode is used on its own, with --answers, --secrets and --apps."
  case "$mode" in
    --check) exec python3 "$ROOT/src/answers.py" check ${MLSK_ANSWERS:+--answers "$MLSK_ANSWERS"} ${MLSK_SECRETS:+--secrets "$MLSK_SECRETS"} ;;
    --plan) exec python3 "$ROOT/src/install_plan.py" ;;
  esac
fi

case "${1:-setup}" in
  test)
    trap 'printf "\nTest run interrupted by Ctrl+C. No installation changes were made.\n" >&2; exit 130' INT
    if ! command -v python3 >/dev/null 2>&1; then
      die 'Python 3 is required to run the test suite.'
    fi
    if ! python3 -c 'import yaml' >/dev/null 2>&1; then
      fail 'PyYAML is required by the tests. Install it with:'
      command_block_err 'sudo apt-get install python3-yaml'
      exit 1
    fi
    if ! command -v age >/dev/null 2>&1 || ! command -v rclone >/dev/null 2>&1; then
      echo 'NOTE: Backup integration checks need age and rclone; affected tests will report SKIPPED.'
    fi
    printf '%s\n' 'Checking Python syntax...'
    python3 -m compileall -q "$ROOT/src" "$ROOT/dev/tests"
    printf '%s\n' 'Checking shell syntax...'
    for script in "$ROOT/install.sh" "$ROOT"/scripts/*.sh; do
      bash -n "$script"
    done
    total=0
    for test in "$ROOT"/dev/tests/test_*.py; do
      [[ -f "$test" ]] || continue
      total=$((total + 1))
    done
    if [[ "$total" -eq 0 ]]; then
      die 'No tests found in the tests directory.'
    fi
    count=0
    failed=0
    status=0
    skipped=()
    test_log="$(mktemp)"
    trap 'rm -f "$test_log"' EXIT
    for test in "$ROOT"/dev/tests/test_*.py; do
      [[ -f "$test" ]] || continue
      printf '\n===== %s =====\n' "${test#"$ROOT"/}"
      if python3 - "$test" 2>&1 <<'PY' | tee "$test_log"

import runpy, signal, sys
from pathlib import Path

script = Path(sys.argv[1]).resolve()
def interrupt(_signum, _frame):
    raise SystemExit(130)

signal.signal(signal.SIGINT, interrupt)
sys.path.insert(0, str(script.parent))
sys.argv = [str(script)]
runpy.run_path(str(script), run_name="__main__")
PY
      then
        count=$((count + 1))
        # A test that cannot run here says SKIPPED; the summary lists it, so a device with age and rclone knows what is left (6.4).
        if grep -q 'SKIPPED' "$test_log"; then skipped+=("$(basename "$test" .py)"); fi
      else
        status=$?
        if [[ "$status" -eq 130 ]]; then
          trap - INT
          printf '\nTest run interrupted by Ctrl+C. No installation changes were made.\n' >&2
          exit "$status"
        fi
        failed="${test#"$ROOT"/}"
        break
      fi
    done
    printf '\nTEST SUMMARY\n────────────\n\n'
    printf '  Python syntax    PASS\n'
    printf '  Shell syntax     PASS\n'
    printf '  Test scripts     %s/%s PASS\n' "$count" "$total"
    printf '  Failed           %s\n' "$failed"
    if [[ "${#skipped[@]}" -gt 0 ]]; then
      printf '  Skipped          %s (they need a tool this server lacks, such as age or rclone): %s\n' "${#skipped[@]}" "${skipped[*]}"
    fi
    if [[ "$status" -eq 0 ]]; then
      printf '\n  Overall result   PASS\n'
    else
      printf '\n  Overall result   FAIL\n'
      exit "$status"
    fi
    ;;
  setup)
    if [[ "$EUID" -eq 0 ]];then
      die 'Run as a regular SSH user, without sudo.'
    fi
    if check_config_state; then
      exec bash "$ROOT/scripts/continue.sh" "$ROOT"
    else
      status=$?
      [[ "$status" -eq 1 ]] || exit "$status"
    fi
    pause_on_interrupt unconfigured
    python3 "$ROOT/src/setup_config.py" setup
    pause_on_interrupt configured
    if check_config_state; then
      :
    else
      status=$?
      [[ "$status" -eq 1 ]] && exit 0
      exit "$status"
    fi
    if [[ ! -t 0 ]];then
      msg 'Configuration ready. Start installation in an interactive SSH session.'
      exit 0
    fi
    start_menu ;;
  settings)
    if [[ "$EUID" -eq 0 ]];then
      die 'Run as a regular SSH user, without sudo.'
    fi
    python3 "$ROOT/src/setup_config.py" check >/dev/null || exit 1
    pause_on_interrupt configured
    change_settings ;;
  continue|auto)
    if [[ "${1:-}" == continue ]] && python3 - "$ROOT" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1] + '/src')
from setup_config import config_path
config = config_path()
state = config.parent / 'storage-reboot.json'
sys.exit(0 if not config.exists() and state.is_file() and not state.is_symlink() else 1)
PY
    then
      pause_on_interrupt unconfigured
      python3 "$ROOT/src/setup_config.py" resume-storage
      if check_config_state; then
        exec bash "$ROOT/scripts/continue.sh" "$ROOT"
      fi
      exit 0
    fi
    exec bash "$ROOT/scripts/continue.sh" "$ROOT" ;;
  detect|check)
    exec python3 "$ROOT/src/server_view.py" "$@" ;;
  report)
    shift
    exec python3 "$ROOT/src/report.py" "$@" ;;
  pin-images)
    shift
    exec python3 "$ROOT/src/pin_images.py" "$@" ;;
  release-check)
    exec python3 "$ROOT/src/release_notes.py" check ;;
  release-notes)
    shift
    exec python3 "$ROOT/src/release_notes.py" notes "$@" ;;
  status)
    exec python3 "$ROOT/src/install_status.py" ;;
  preflight|phones)
    exec bash "$ROOT/scripts/$1.sh" "$ROOT" ;;
  restore)
    shift
    if [[ "$EUID" -eq 0 ]];then
      die 'Run as a regular SSH user, without sudo.'
    fi
    [[ $# -le 1 ]] || die 'Use: bash install.sh restore [FILE or FOLDER]'
    exec bash "$ROOT/scripts/restore.sh" "$ROOT" "$@" ;;
  refresh-cli)
    if [[ "$EUID" -eq 0 ]];then
      die 'Run as a regular SSH user, without sudo.'
    fi
    stacks="$(python3 "$ROOT/src/setup_config.py" get paths.stacks_dir)"
    if [[ ! -f "$stacks/_lab/labctl.py" || ! -x /usr/local/bin/mlsk ]];then
      fail 'mlsk is not installed yet. Run'
      command_block_err 'bash install.sh continue'
      exit 1
    fi
    source "$ROOT/scripts/lab-sources.sh"
    lab_install_sources "$ROOT" "$stacks/_lab" sudo
    sudo chmod 0755 "$stacks/_lab/labctl.py"
    pointer="$(mktemp)"
    printf '%s\n' "$ROOT" >"$pointer"
    sudo install -m 0644 "$pointer" "$stacks/_lab/clone-root"
    rm -f "$pointer"
    # The Telegram bot is a running program: it uses the new code only after a restart. Nothing happens when it is off.
    if systemctl is-active --quiet melsankel-telegram.service; then
      sudo systemctl restart melsankel-telegram.service || warn 'The Telegram bot was not restarted. Run: sudo mlsk telegram bot enable'
    fi
    ok 'mlsk is updated. Check it with:'
    command_block 'mlsk help'
    ;;
  snapshot)
    shift
    if [[ "$EUID" -eq 0 ]];then exec python3 "$ROOT/src/snapshot.py" "$@";fi
    exec sudo MLSK_ROOT="$ROOT" python3 "$ROOT/src/snapshot.py" "$@" ;;
  reset)
    if [[ "$EUID" -eq 0 ]];then exec python3 "$ROOT/src/reset_state.py";fi
    exec sudo python3 "$ROOT/src/reset_state.py" ;;
  uninstall)
    shift
    if [[ "$EUID" -eq 0 ]];then
      exec python3 "$ROOT/src/uninstall.py" "$@"
    fi
    ssh_peer="${SSH_CONNECTION:-}"
    exec sudo MLSK_SSH_PEER="${ssh_peer%% *}" MLSK_ROOT="$ROOT" python3 "$ROOT/src/uninstall.py" "$@" ;;
  --help|-h|help)
    shift
    help_msg "${1:-}" ;;
  system|session|tailscale|tailscale-route|generate|dns-core|domain-cert|core|vault-cli|pull|monitoring)
    fail 'This is not a separate command. Continue the installation with:'
    command_block_err 'bash install.sh continue'
    exit 3 ;;
  *)
    fail "There is no command '$1'."
    help_msg >&2
    exit 2 ;;
esac
