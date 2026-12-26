#!/usr/bin/env bash
# NetworkManager leaves the interfaces of the containers (veth*) alone. When the server has a static address, the DHCP profile of
# the system is free again. On Raspberry Pi OS it is bound to no interface, so NetworkManager started it on interfaces of Docker
# (found 26. 12. 2026). `managed=0` in a [device] section was tried on the device and did not help, this does. `+=` keeps what
# the owner has set. Sourced by system.sh; needs `journal` of common.sh.
CONTAINER_NETWORK_FILE=/etc/NetworkManager/conf.d/90-melsankel.conf
leave_container_interfaces() {
  local file="$CONTAINER_NETWORK_FILE"
  systemctl is-active --quiet NetworkManager || return 0
  [[ ! -e "$file" ]] || return 0
  journal dir-before "$(dirname "$file")"
  mkdir -p "$(dirname "$file")"
  journal file-before "$file"
  printf '# Written by melSanKel. The interfaces of the containers belong to Docker.\n[keyfile]\nunmanaged-devices+=interface-name:veth*\n' >"$file"
  chmod 0644 "$file"
  journal file-after "$file"
  # Without the reload it counts from the next start of the server, which follows step 2 on most systems.
  nmcli general reload conf >/dev/null 2>&1 || true
}
