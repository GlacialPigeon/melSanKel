#!/usr/bin/env bash
source "${1:?}/scripts/common.sh"
need_root
requires system
check_host
if ! command -v tailscale >/dev/null 2>&1;then
  os_family="$(cfg system.os_family)"
  os_codename="$(cfg system.os_codename)"
  keyring=/usr/share/keyrings/tailscale-archive-keyring.gpg
  tmpkey="$(mktemp)"
  trap 'rm -f -- "$tmpkey"' EXIT
  curl -fsSL --retry 3 "https://pkgs.tailscale.com/stable/$os_family/$os_codename.noarmor.gpg" -o "$tmpkey"
  # Only the pinned key is used (R5); nothing is written before it is checked.
  python3 "$ROOT/src/os_support.py" verify-key tailscale "$tmpkey" || {
    die_with "The Tailscale signing key does not have the expected fingerprint $(python3 "$ROOT/src/os_support.py" fingerprint tailscale). Nothing was installed from it." \
      'Find out why before you resume. The key came from:' \
      "echo https://pkgs.tailscale.com/stable/$os_family/$os_codename.noarmor.gpg"
  }
  journal file-before "$keyring"
  journal file-before /etc/apt/sources.list.d/tailscale.list
  install -d -m 0755 /usr/share/keyrings
  install -m 0644 "$tmpkey" "$keyring"
  curl -fsSL --retry 3 "https://pkgs.tailscale.com/stable/$os_family/$os_codename.tailscale-keyring.list" -o /etc/apt/sources.list.d/tailscale.list
  journal file-after "$keyring"
  journal file-after /etc/apt/sources.list.d/tailscale.list
  journal package tailscale
  run_step --hidden "Updating package lists" apt-get -o DPkg::Lock::Timeout=300 update
  apt_install_step "Installing Tailscale" apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends tailscale
  journal package-applied tailscale
else
  ok 'Tailscale is already installed'
  if ! systemctl is-active --quiet tailscaled;then
    warn 'Tailscale is installed but inactive. Enable it and continue:'
    command_block_err 'sudo systemctl enable --now tailscaled' 'bash install.sh continue'
    exit 1
  fi
fi
if ! systemctl is-active --quiet tailscaled;then
  run_step --hidden 'Starting the Tailscale service' systemctl enable --now tailscaled
fi
# The settings melSanKel changes later are written down as they are now, before the login (U4).
tailscale debug prefs | journal tailscale-prefs || warn 'The Tailscale settings could not be recorded.'
complete tailscale

