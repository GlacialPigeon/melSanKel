#!/usr/bin/env bash
# Step 1: everything that can stop the installation is checked before any change.
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_user
check_host
# This check is for a server before the installation: afterwards Docker and the ports are taken by melSanKel itself.
if has_completed system; then
  if has_completed core-complete; then
    ok 'melSanKel is already installed on this server'
    msg ''
    msg 'This check is only for a server before the installation.'
    msg 'To check your services:'
    msg ''
    command_block 'mlsk doctor'
  else
    ok 'This server has passed the check already'
    msg ''
    msg 'Continue the installation with:'
    msg ''
    command_block 'bash install.sh continue'
  fi
  exit 0
fi
# Root is needed to read the change journal (was Docker installed by an earlier run of this installer?)
# and the names of the programs that listen on ports.
sudo MLSK_ANSWERS="${MLSK_ANSWERS:-}" python3 "$ROOT/src/host_checks.py" preflight "$ROOT"
