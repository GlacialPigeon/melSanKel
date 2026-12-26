#!/usr/bin/env bash
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
source "$1/scripts/lab-sources.sh"
need_root
requires system
check_host
# One line on the screen: the work itself runs in the second call, and its output goes to install-details.log.
if [[ "${2:-}" != write ]]; then
  services="$(python3 - "$ROOT" <<'PY'
import sys
sys.path.insert(0,sys.argv[1]+"/src")
from catalogue import selected_apps
print(len(list(selected_apps())))
PY
)"
  run_step --done "Configuration of $services services is ready" 'Preparing the configuration of the services' \
    bash "$ROOT/scripts/generate.sh" "$ROOT" write
  complete generate
  exit 0
fi

user="$(cfg system.username)"
uid="$(cfg system.uid)"
gid="$(cfg system.gid)"
stacks="$(cfg paths.stacks_dir)"
journal create-root "$stacks"
# The external Compose network is created once with an explicit ownership label.
if docker network inspect mlsk_lab >/dev/null 2>&1; then
  label="$(docker network inspect mlsk_lab --format '{{index .Labels "io.melsankel.managed"}}')"
  [[ "$label" == true ]] || {
    die 'Docker network mlsk_lab already exists but is not marked melSanKel-managed.'
  }
  # A label alone is not proof of ownership: require a prior journal event.
  if ! python3 - "$ROOT" <<'PY'
import sys
sys.path.insert(0,sys.argv[1]+"/src")
from change_journal import _events
sys.exit(0 if any(e.get("kind")=="docker_network" and e.get("name")=="mlsk_lab"
                  and e.get("status") in ("planned","applied") for e in _events()) else 1)
PY
  then
    die 'Existing Docker network has no melSanKel ownership record.'
  fi
  journal network mlsk_lab applied
else
  journal network mlsk_lab planned
  docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
  journal network mlsk_lab applied
fi
proxy_cidr="$(docker network inspect mlsk_lab | python3 -c '
import ipaddress,json,sys
net=json.load(sys.stdin)[0]
ranges=[str(ipaddress.ip_network(item["Subnet"],strict=False))
        for item in net.get("IPAM",{}).get("Config",[])
        if item.get("Subnet") and ipaddress.ip_network(item["Subnet"],strict=False).version==4]
if len(ranges)!=1:raise SystemExit("Missing or ambiguous Docker IPv4 subnet")
print(ranges[0])
')"
[[ -n "$proxy_cidr" ]] || { die 'Docker network subnet cannot be detected.'; }
export MLSK_DOCKER_CIDR="$proxy_cidr"
# Declare ownership of each fresh project before creating any app data.
# Existing unregistered directories are never silently adopted.
# The list comes from a plain assignment, so a failing Python stops the script here (R7);
# `for name in $(...)` would run no iteration and hide the failure.
app_slugs="$(python3 - "$ROOT" <<'PY'
import sys
sys.path.insert(0,sys.argv[1]+"/src")
from catalogue import selected_apps
for item in selected_apps(): print(item.slug)
PY
)"
[[ -n "$app_slugs" ]] || die 'The list of core services could not be read, so nothing was prepared.'
while IFS= read -r name; do
  journal create-dir "$stacks/$name" </dev/null
done <<<"$app_slugs"
for name in _lab; do
  journal create-dir "$stacks/$name"
done
install -d -o "$uid" -g "$gid" -m 0755 "$stacks/_lab"
lab_install_sources "$ROOT" "$stacks/_lab"
chmod 0755 "$stacks/_lab/labctl.py"
# `mlsk report` finds the clone through this pointer.
printf '%s\n' "$ROOT" >"$stacks/_lab/clone-root"
chmod 0644 "$stacks/_lab/clone-root"
journal file-before /etc/melsankel-config-path
python3 - "$ROOT" > /etc/melsankel-config-path <<'PY'
import sys
sys.path.insert(0,sys.argv[1]+'/src')
from setup_config import config_path
print(config_path())
PY
chmod 0644 /etc/melsankel-config-path
journal file-after /etc/melsankel-config-path
python3 - "$stacks" "$uid" "$gid" <<'PY'
import os,sys
from pathlib import Path
stacks=Path(sys.argv[1]);uid=int(sys.argv[2]);gid=int(sys.argv[3])
sys.path.insert(0,str(stacks/'_lab'))
from catalogue import render
report=render(stacks)
for a in report:
    d=stacks/a['slug']
    os.chown(d,uid,gid)
    for f in (d/'.env',d/'compose.yaml'):
        os.chown(f,uid,gid)
    if a['slug']=='wud':
        os.chown(stacks/'wud/notifications.env',uid,gid)
for name in ['autokuma/monitors','_lab']:
    d=stacks/name
    if not d.exists():continue
    os.chown(d,uid,gid)
    if name=='autokuma/monitors':
        for f in d.iterdir():
            if f.is_file():os.chown(f,uid,gid)
for f in [stacks/'_lab/apps.json',stacks/'_lab/pihole-hosts.txt']:
    os.chown(f,uid,gid)
status=stacks/'_lab/pull-status.json'
if status.exists():os.chown(status,uid,gid)
for cache in [stacks/'_lab/__pycache__',*sorted((stacks/'_lab').glob('*/__pycache__'))]:
    if cache.exists():
        os.chown(cache,uid,gid)
        for f in cache.iterdir():
            if f.is_file():os.chown(f,uid,gid)
PY
journal file-before /usr/local/bin/mlsk
printf '#!/usr/bin/env bash\nexec python3 %q "$@"\n' "$stacks/_lab/labctl.py" >/usr/local/bin/mlsk
chmod 0755 /usr/local/bin/mlsk
journal file-after /usr/local/bin/mlsk
# Tab completion (7.7), only where the shell has a folder for it.
if [[ -d /etc/bash_completion.d ]];then
  journal file-before /etc/bash_completion.d/mlsk
  install -m 0644 "$ROOT/scripts/mlsk.bash-completion" /etc/bash_completion.d/mlsk
  journal file-after /etc/bash_completion.d/mlsk
fi
journal file-before /etc/hosts
# cloud-init (Raspberry Pi OS, Ubuntu) rebuilds /etc/hosts from its template at every start.
cloud_template=/etc/cloud/templates/hosts.debian.tmpl
if [[ -f "$cloud_template" ]] && grep -q "'manage_etc_hosts' as True" /etc/hosts;then
  journal file-before "$cloud_template"
else
  cloud_template=
fi
# Seal identity of every actually created directory after successful render.
created_slugs="$(python3 - "$stacks" <<'PY'
import json,sys
from pathlib import Path
root=Path(sys.argv[1])
for app in json.loads((root/'_lab/apps.json').read_text()):
    print(app['slug'])
PY
)"
[[ -n "$created_slugs" ]] || die 'The list of prepared services could not be read, so nothing was sealed.'
while IFS= read -r name; do
  journal seal-dir "$stacks/$name" </dev/null
  journal seal-compose "$stacks/$name/compose.yaml" </dev/null
done <<<"$created_slugs"
for name in _lab; do journal seal-dir "$stacks/$name"; done
python3 "$stacks/_lab/host_dns.py" "$stacks/_lab/apps.json" /etc/hosts ${cloud_template:+"$cloud_template"}
journal file-after /etc/hosts
[[ -z "$cloud_template" ]] || journal file-after "$cloud_template"
mlsk validate

