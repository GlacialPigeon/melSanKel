#!/usr/bin/env bash
# The packages of step 2, in one place: system.sh installs them and package_plan shows them before anything is installed.
base_packages=(ca-certificates curl gnupg openssl python3 python3-yaml iproute2 util-linux e2fsprogs age rclone smartmontools)
docker_packages=(docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin)

# The only place of the Bash part that knows apt and dpkg (the Python part: src/packages.py).
package_update() { run_step --hidden "Updating package lists" apt-get -o DPkg::Lock::Timeout=300 update; }
# package_install [--hidden] LABEL PACKAGE...: what apt adds is written to the journal (apt_install_step).
package_install() {
  local options=()
  if [[ "$1" == --hidden ]]; then options=(--hidden); shift; fi
  local label="$1"; shift
  apt_install_step ${options[@]+"${options[@]}"} "$label" apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends "$@"
}
package_architecture() { dpkg --print-architecture; }
package_installed() { dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null | grep -qx installed; }

# What will be installed, by purpose and with its source, and what this server has already. Nothing is printed when
# nothing is missing.
package_plan() {
  local package present=() new=() rows=''
  add_row() {
    local label="$1" source="$2"
    shift 2
    new=()
    for package in "$@"; do
      if package_installed "$package"; then present+=("$package"); else new+=("$package"); fi
    done
    if ((${#new[@]})); then rows+="$label"$'\t'"$(join_list "${new[@]}")${source:+ (from $source)}"$'\n'; fi
  }
  add_row System '' "${base_packages[@]}"
  add_row Docker download.docker.com "${docker_packages[@]}"
  if command -v tailscale >/dev/null 2>&1; then present+=(tailscale); else add_row Tailscale pkgs.tailscale.com tailscale; fi
  if command -v node >/dev/null 2>&1; then present+=(nodejs); else add_row Node.js deb.nodesource.com nodejs; fi
  if command -v bw >/dev/null 2>&1; then present+=(@bitwarden/cli); else rows+=$'Bitwarden\t@bitwarden/cli (from npm)\n'; fi
  unset -f add_row
  [[ -n "$rows" ]] || return 0
  msg '  melSanKel will install these packages:'
  msg ''
  if ((${#present[@]})); then rows+=$'\nAlready here\t'"$(join_list "${present[@]}")"$'\n'; fi
  _tf columns <<<"$rows"
  msg ''
}
