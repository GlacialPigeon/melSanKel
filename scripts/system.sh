#!/usr/bin/env bash
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
source "$ROOT/scripts/packages.sh"
need_root
check_host
user="$(cfg system.username)"
# The system and the processor were checked in the setup and in step 1. They are checked again here, because this
# script changes the server (R13, T28).
python3 "$ROOT/src/os_support.py" check || die 'Nothing was changed.'
os_family="$(cfg system.os_family)"
os_codename="$(cfg system.os_codename)"

# The server was checked in step 1: no other container runtime is installed (16.1).
# After an interrupted run only the Docker that melSanKel installed itself can be here.
docker_source=/etc/apt/sources.list.d/docker.sources
docker_source_not_ours() {
  die_with "The Docker package source $docker_source already exists, but melSanKel did not create it. Nothing was changed." \
    'Check the file. Remove it yourself if you do not need it, or install on a clean server. To read it:' \
    "cat $docker_source"
}

# A previous interrupted run may have created repository files with restrictive
# permissions. Only repair files whose current content is sealed in our journal.
owned_apt_file() {
  journal plan | python3 -c 'import json,sys; path=sys.argv[1]; items=json.load(sys.stdin); sys.exit(0 if any(x.get("kind")=="file" and x.get("path")==path and x.get("status")=="READY_TO_REVERT" for x in items) else 1)' "$1"
}
if [[ -e "$docker_source" ]]; then
  if ! owned_apt_file "$docker_source" || ! owned_apt_file /etc/apt/keyrings/docker.asc; then
    docker_source_not_ours
  fi
  chmod 0644 /etc/apt/keyrings/docker.asc "$docker_source"
fi

python3 - "$ROOT" <<'PYBOOT'
import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]+'/src')
from setup_config import config_path
from change_journal import record_package
receipt=config_path().parent/'bootstrap-packages.json'
if receipt.exists():
    for package,state in json.loads(receipt.read_text()).items():
        record_package(package,state['previous'])
        if state['applied']:record_package(package,state['previous'],'applied')
PYBOOT
export DEBIAN_FRONTEND=noninteractive
# Record package ownership before apt modifies the system.
packages_present=()
packages_new=()
for pkg in "${base_packages[@]}"; do
  if package_installed "$pkg"; then
    journal package "$pkg" --previous
    packages_present+=("$pkg")
  else
    journal package "$pkg"
    packages_new+=("$pkg")
  fi
done
run_step --hidden "Updating package lists" apt-get -o DPkg::Lock::Timeout=300 update
if ((${#packages_new[@]})); then package_label='Installing system packages'; else package_label='Checking system packages'; fi
# No service of these packages may start while they are installed: smartmontools would start `smartd` at once, which sends
# SMART commands to every disk, and some USB bridges stop answering them (the system disk then drops out, found on a
# machine that boots from a USB SSD). Debian asks /usr/sbin/policy-rc.d before it starts a service; code 101 says no.
policy_rc=/usr/sbin/policy-rc.d
policy_created=0
if [[ ! -e $policy_rc ]]; then
  printf '#!/bin/sh\nexit 101\n' >"$policy_rc"
  chmod 0755 "$policy_rc"
  policy_created=1
  trap 'rm -f "$policy_rc"' EXIT
fi
apt_install_step "$package_label" apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends "${base_packages[@]}"
if ((policy_created)); then rm -f "$policy_rc"; trap - EXIT; fi
for pkg in "${base_packages[@]}"; do journal package-applied "$pkg"; done
# smartmontools would start its own background check; `mlsk watch` reads the disk every six hours instead (36.5).
if systemctl list-unit-files smartmontools.service >/dev/null 2>&1 && ! printf '%s\n' ${packages_present[@]+"${packages_present[@]}"} | grep -qx smartmontools; then
  systemctl disable --now smartmontools.service >/dev/null 2>&1 || true
fi
python3 "$ROOT/src/installer_storage.py" prepare

# Before Docker makes its first interface.
source "$ROOT/scripts/container-network.sh"
leave_container_interfaces

# Docker's official repository.
install -d -m 0755 /etc/apt/keyrings
if [[ ! -f /etc/apt/keyrings/docker.asc ]]; then
  journal file-before /etc/apt/keyrings/docker.asc
  curl -fsSL --retry 3 "https://download.docker.com/linux/$os_family/gpg" -o /etc/apt/keyrings/docker.asc
  chmod 0644 /etc/apt/keyrings/docker.asc
  journal file-after /etc/apt/keyrings/docker.asc
fi
# The key is read in a temporary key ring (R15), and only the pinned fingerprint is accepted (R5).
python3 "$ROOT/src/os_support.py" verify-key docker /etc/apt/keyrings/docker.asc || {
  die_with "The Docker signing key /etc/apt/keyrings/docker.asc does not have the expected fingerprint $(python3 "$ROOT/src/os_support.py" fingerprint docker). Nothing was installed from it." \
    'Find out why before you resume. To look at the key:' \
    'gpg --show-keys /etc/apt/keyrings/docker.asc'
}
if [[ -e "$docker_source" ]]; then
  owned_apt_file "$docker_source" || docker_source_not_ours
else
  journal file-before "$docker_source"
  deb_arch="$(dpkg --print-architecture)"
  cat >/etc/apt/sources.list.d/docker.sources <<SOURCES
Types: deb
URIs: https://download.docker.com/linux/$os_family
Suites: $os_codename
Components: stable
Architectures: $deb_arch
Signed-By: /etc/apt/keyrings/docker.asc
SOURCES
  chmod 0644 /etc/apt/sources.list.d/docker.sources
  journal file-after /etc/apt/sources.list.d/docker.sources
fi
docker_new=()
for pkg in "${docker_packages[@]}"; do
  if package_installed "$pkg"; then
    journal package "$pkg" --previous
  else
    journal package "$pkg"
    docker_new+=("$pkg")
  fi
done
# Folders the Docker packages and the storage step may create are noted first, so the removal takes only what is new (U14).
for dir in /etc/docker /etc/containerd /etc/systemd/system/docker.service.d /etc/systemd/system/containerd.service.d; do
  journal dir-before "$dir"
done
run_step --hidden "Updating package lists" apt-get -o DPkg::Lock::Timeout=300 update
if ((${#docker_new[@]})); then package_label='Installing Docker'; else package_label='Checking Docker packages'; fi
apt_install_step "$package_label" apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends "${docker_packages[@]}"
for pkg in "${docker_packages[@]}"; do
  journal package-applied "$pkg"
done
run_step --hidden 'Starting the Docker service' systemctl enable --now docker
python3 "$ROOT/src/configure_storage.py"

run_step --hidden 'Checking Docker' bash -c 'docker info && docker compose version'
# Membership is recorded before change. A new SSH session is needed.
bash "$ROOT/scripts/permissions.sh" "$ROOT" --add-docker-group >/dev/null
# Some boards count the memory of containers only when the boot line says so. It needs the restart that follows.
python3 "$ROOT/src/kernel_memory.py" enable
complete system

