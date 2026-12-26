#!/usr/bin/env bash
# Shared terminal output. Styling, symbols, wrapping and blank-line handling live
# in src/terminal_format.py; this file only calls it. Colours switch off by
# themselves when the output is not a terminal or TERM=dumb (no user setting).
if [[ -t 1 && "${TERM:-}" != dumb ]]; then
  C_RESET=$'\033[0m'; C_BOLD=$'\033[1m'; C_DIM=$'\033[2m'; C_GREEN=$'\033[32m'
  C_YELLOW=$'\033[1;33m'; C_RED=$'\033[31m'; C_CYAN=$'\033[36m'
else
  C_RESET=''; C_BOLD=''; C_DIM=''; C_GREEN=''; C_YELLOW=''; C_RED=''; C_CYAN=''
fi

# One small file per run remembers whether the last printed line was blank, so
# two sections in a row never leave two blank lines (each helper call is its own
# Python process). It is created on first use and removed when the creating
# shell exits; exec keeps the PID, so the owner check also holds after
# `exec bash continue.sh`.
_ensure_out_state() {
  [[ -z "${MLSK_OUT_STATE:-}" ]] || return 0
  local file
  file="$(mktemp "${TMPDIR:-/tmp}/mlsk-out.XXXXXX" 2>/dev/null)" || return 0
  export MLSK_OUT_STATE="$file" MLSK_OUT_OWNER="$$" MLSK_OUT_SCREEN="$_out_screen"
  trap 'rm -f -- "${MLSK_OUT_STATE:-}"' EXIT
}
_ensure_owner_trap() {
  [[ -n "${MLSK_OUT_STATE:-}" && "${MLSK_OUT_OWNER:-}" == "$$" ]] || return 0
  trap 'rm -f -- "${MLSK_OUT_STATE:-}"' EXIT
}

# Where this run prints (stdout and stderr): what a helper writes anywhere else does not count as the last line on screen.
_out_screen="$(stat -L -c '%d:%i' "/proc/$$/fd/1" "/proc/$$/fd/2" 2>/dev/null | tr '\n' ' ')" || _out_screen=''
_TERMINAL_PY="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../src" && pwd)/terminal_format.py"
_ensure_owner_trap
_tf() { _ensure_out_state; python3 "$_TERMINAL_PY" "$@"; }
# After a question that another program asked (the password of sudo) the last line on screen is not blank.
after_prompt() { [[ -z "${MLSK_OUT_STATE:-}" ]] || printf 0 2>/dev/null >"$MLSK_OUT_STATE" || true; }
# sudo empties the environment. Where the last line of the screen is kept goes along, so a part that runs as root and the
# heading after it agree on it; so does whether a list of services is being written. Options of sudo itself (sudo -v) are passed on as they are.
sudo() {
  if [[ -n "${MLSK_OUT_STATE:-}" && "${1:--}" != -* ]]; then
    set -- env "MLSK_OUT_STATE=$MLSK_OUT_STATE" "MLSK_OUT_SCREEN=${MLSK_OUT_SCREEN:-}" "MLSK_SERVICE_LIST=${MLSK_SERVICE_LIST:-}" "$@"
  fi
  command sudo "$@"
}
msg() { _tf text "$*"; }
ok() { _tf status success "$*"; }
warn() { _tf status warning "$*" >&2; }
fail() { _tf status error "$*" >&2; }
info() { _tf status info "$*"; }
note() { _tf note "$*"; }
# One error block on stderr, then stop. The only way scripts report an error.
die() { _tf error "$@" >&2; exit 1; }
section() {
  _tf heading "$*"
}
color_text() {
  local color="$1"
  shift
  printf '%s%s%s' "${!color}" "$*" "$C_RESET"
}
terminal_text() { _tf text; }
# An error that says what to do: the message, one explanation, the commands
# to run (all on stderr), then stop. The caller's Resume block follows it.
# Usage: die_with MESSAGE ADVICE [COMMAND...]
die_with() {
  local message="$1" advice="$2"
  shift 2
  fail "$message"
  [[ -z "$advice" ]] || _tf text "  $advice" >&2
  (($# == 0)) || command_block_err "$@"
  exit 1
}
# "a, b, c" for the words given (empty output for none).
join_list() {
  local joined='' value
  for value in "$@"; do
    [[ -z "$joined" ]] || joined+=', '
    joined+="$value"
  done
  printf '%s' "$joined"
}
# Commands are printed plain, one per line, never wrapped (no frame to copy).
command_block() { _command_block_to 1 '' "$@"; }
command_block_err() { _command_block_to 2 '' "$@"; }
# command_block_at server|computer CMD...: the same, with "Run on ..." above.
command_block_at() { local where="$1"; shift; _command_block_to 1 "$where" "$@"; }
command_block_at_err() { local where="$1"; shift; _command_block_to 2 "$where" "$@"; }
_command_block_to() {
  local output_fd="$1" where="$2"
  shift 2
  if [[ -n "$where" ]]; then
    _tf commands --where "$where" "$@" >&"$output_fd"
  else
    _tf commands "$@" >&"$output_fd"
  fi
}
resume_install() {
  msg '  Resume:'
  command_block 'bash install.sh continue'
}
resume_install_err() {
  _tf text '  Resume:' >&2
  command_block_err 'bash install.sh continue'
}
