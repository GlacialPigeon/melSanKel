#!/usr/bin/env bash
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_root
check_host
for file in service timer; do journal file-before "/etc/systemd/system/melsankel-watch.$file"; done
journal file-before /etc/systemd/system/melsankel-boot.service
cat >/etc/systemd/system/melsankel-watch.service <<'SERVICE'
[Unit]
Description=melSanKel host checks
After=docker.service
Requires=docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/bin/mlsk internal watch-run
SERVICE
cat >/etc/systemd/system/melsankel-watch.timer <<'TIMER'
[Unit]
Description=melSanKel host checks every five minutes
[Timer]
OnBootSec=10min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
TIMER
# After a power cut Pi-hole starts first, the rest in order, then one message (7.5). ExecStop marks a clean shutdown.
cat >/etc/systemd/system/melsankel-boot.service <<'BOOT'
[Unit]
Description=melSanKel start order and notice after a restart
After=docker.service network-online.target
Requires=docker.service
Wants=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
TimeoutStartSec=30min
TimeoutStopSec=30
ExecStart=/usr/local/bin/mlsk internal boot-run
ExecStop=/usr/local/bin/mlsk internal boot-stop
[Install]
WantedBy=multi-user.target
BOOT
for file in service timer; do journal file-after "/etc/systemd/system/melsankel-watch.$file"; done
journal file-after /etc/systemd/system/melsankel-boot.service
systemctl daemon-reload
run_step --hidden 'Starting the server checks' systemctl enable --now melsankel-watch.timer
# What happens from now on, so without the time the command took.
ok 'Server checks run every 5 minutes and warn you if something is wrong'
# Started now, silently (it is long after the boot): the unit must be active for ExecStop to mark the next shutdown.
run_step --hidden 'Starting the restart notice' systemctl enable --now melsankel-boot.service
complete watch-timer
