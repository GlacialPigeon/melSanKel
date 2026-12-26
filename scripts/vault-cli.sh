#!/usr/bin/env bash
source "${1:?}/scripts/common.sh"
need_root
# The Bitwarden CLI stores the core logins in the Vaultwarden of the owner (step 8). It needs Node.js 24 or newer.
if command -v bw >/dev/null 2>&1; then
  ok 'The Bitwarden CLI is already installed'
  exit 0
fi
node_major=0
if command -v node >/dev/null 2>&1; then
  node_major="$(node -p 'parseInt(process.versions.node.split(".")[0],10)' 2>/dev/null || echo 0)"
fi
if [[ "$node_major" -lt 24 ]]; then
  if [[ "$node_major" -gt 0 ]];then
    die_with "Node.js $(node --version 2>/dev/null || echo "$node_major") is installed, but the Bitwarden CLI needs version 24 or newer. melSanKel does not upgrade an existing Node.js, so nothing was changed." \
      'Upgrade Node.js to version 24 or newer yourself (or remove it if nothing else uses it), check it, then resume:' \
      'node --version'
  fi
  export DEBIAN_FRONTEND=noninteractive
  apt_install_step --hidden "Installing Node.js prerequisites" apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends ca-certificates curl gnupg
  install -d -m 0755 /etc/apt/keyrings
  journal file-before /etc/apt/keyrings/nodesource.gpg
  journal file-before /etc/apt/sources.list.d/nodesource.sources
  tmpkey="$(mktemp)"
  gpg_home="$(mktemp -d)"
  trap 'rm -rf -- "$tmpkey" "$gpg_home"' EXIT
  curl -fsSL --retry 3 https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key -o "$tmpkey"
  # Only the pinned key is used (R5); nothing is written before it is checked.
  python3 "$ROOT/src/os_support.py" verify-key nodesource "$tmpkey" || {
    die_with "The NodeSource signing key does not have the expected fingerprint $(python3 "$ROOT/src/os_support.py" fingerprint nodesource). Nothing was installed from it." \
      'Find out why before you resume. The key came from:' \
      'echo https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key'
  }
  gpg --batch --yes --homedir "$gpg_home" --dearmor -o /etc/apt/keyrings/nodesource.gpg "$tmpkey"
  chmod 0644 /etc/apt/keyrings/nodesource.gpg
  journal file-after /etc/apt/keyrings/nodesource.gpg
  cat > /etc/apt/sources.list.d/nodesource.sources <<REPO
Types: deb
URIs: https://deb.nodesource.com/node_24.x
Suites: nodistro
Components: main
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/nodesource.gpg
REPO
  journal file-after /etc/apt/sources.list.d/nodesource.sources
  journal package nodejs
  run_step --hidden "Updating package lists" apt-get -o DPkg::Lock::Timeout=300 update
  apt_install_step "Installing Node.js" apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends nodejs
  journal package-applied nodejs
fi
if ! command -v npm >/dev/null 2>&1; then
  apt_install_step "Installing npm" apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends npm
fi
node_major="$(node -p 'parseInt(process.versions.node.split(".")[0],10)')"
[[ "$node_major" -ge 24 ]] || {
  die_with "Node.js $(node --version 2>/dev/null || echo "$node_major") is installed, but version 24 or newer is required. The Bitwarden CLI was not installed." \
    'Check which Node.js package apt installed, then resume:' \
    'node --version' 'apt-cache policy nodejs'
}
# npm keeps its cache in the home folder of root; the removal deletes it only if it was not there before (U8).
journal dir-before /root/.npm
# The version is pinned in src/package_pins.json (R5). While it is not pinned, the newest version is
# used and the owner is told, so the installation still works.
bw_version="$(python3 - "$ROOT/src/package_pins.json" <<'PY'
import json,sys
print(json.load(open(sys.argv[1]))["bitwarden-cli"].get("version") or "")
PY
)"
if [[ -z "$bw_version" ]]; then
  warn 'The Bitwarden CLI version is not pinned yet. The newest version is installed.'
  bw_version="$(npm view @bitwarden/cli version)"
  [[ -n "$bw_version" ]] || die 'npm did not report a version of the Bitwarden CLI.'
fi
journal bw-cli
run_step --done "Installed Bitwarden CLI" "Installing Bitwarden CLI $bw_version" npm install --no-audit --no-fund --global "@bitwarden/cli@$bw_version"
journal bw-cli-applied
command -v bw >/dev/null || {
  die_with 'The Bitwarden CLI was installed with npm, but the command bw cannot be found.' \
    'Check where npm puts global commands, then resume:' \
    'npm config get prefix'
}
