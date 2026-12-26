#!/usr/bin/env bash
# Check sudo safely. Optionally add the configured user to Docker group.
# The installation runs it with --quiet: only a problem is shown. A person asks with `bash install.sh check`.
set -Eeuo pipefail
ROOT="${1:?}"
source "$ROOT/scripts/common.sh"
user="$(cfg system.username)"
quiet=0
[[ "${2:-}" != "--quiet" ]] || quiet=1
say() { if ((quiet)); then return 0; fi; "$@"; }

if [[ "${2:-}" == "--add-docker-group" ]]; then
  need_root
  check_host
  getent group docker >/dev/null || {
    die 'The docker group does not exist yet. Install Docker first.';
  }
  if id -nG "$user" | tr ' ' '\n' | grep -qx docker; then
    msg 'User already belongs to the docker group.'
    exit 0
  fi
  journal group "$user" docker
  usermod -aG docker "$user"
  journal group-applied "$user" docker
  ok "$user was added to the docker group"
  exit 0
fi

need_user
check_host
if ! type -P sudo >/dev/null 2>&1; then
  fail 'The sudo command is not installed, and melSanKel needs it. An existing administrator must set it up once.'
  command_block_at_err 'To open an administrator session, run on this server:' 'su -'
  command_block_at_err "In that administrator session, install sudo and add $user to the sudo group:" \
    'apt-get update' 'apt-get install sudo' "usermod -aG sudo $user"
  command_block_at_err 'Then leave the administrator session. Disconnect from SSH and connect again before you resume:' 'exit'
  exit 1
fi
sudo_asks=0
sudo -n -v >/dev/null 2>&1 || sudo_asks=1
if ! sudo -v; then
  fail "Your account ($user) has no working sudo access, and melSanKel needs it for system changes."
  command_block_at_err 'An administrator can add it to the sudo group. Run as root on this server:' "usermod -aG sudo $user"
  msg 'Afterwards disconnect from SSH and connect again before you resume.' >&2
  exit 1
fi
if ((sudo_asks)); then after_prompt; fi
say ok 'Administrator access is ready'
if command -v docker >/dev/null 2>&1 && getent group docker >/dev/null; then
  if id -nG "$user" | tr ' ' '\n' | grep -qx docker; then
    if id -nG | tr ' ' '\n' | grep -qx docker; then
      say ok 'Docker access is active in this SSH session'
    else
      say msg 'Docker access is not active in this SSH session yet. It becomes active after you reconnect over SSH.'
      exit 4
    fi
  else
    sudo bash "$ROOT/scripts/permissions.sh" "$ROOT" --add-docker-group
    say msg 'Docker access becomes active after you reconnect over SSH.'
    exit 4
  fi
else
  say msg 'Docker access will be prepared during system setup.'
fi
