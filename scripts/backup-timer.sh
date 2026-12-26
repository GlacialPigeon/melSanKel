#!/usr/bin/env bash
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_root
requires first-backup
check_host
# The schedule comes from the settings; the units are written by backup_timer.py, which also records them in the journal.
python3 "$ROOT/src/backup_timer.py" apply
complete backup-timer
msg ''
ok "$(python3 "$ROOT/src/backup_timer.py" sentence). Change it with: mlsk backup configure"
