#!/usr/bin/env bash
# P2: restic through rclone to Samba and to SFTP. The share is never mounted.
set -Eeuo pipefail
work="$(mktemp -d)"; cd "$work"
pass() { echo "PASS  $*"; }
user="$(id -un)"; secret="$(openssl rand -hex 12)"
mkdir -p share sftp data; export RCLONE_CONFIG="$work/rclone.conf" RESTIC_PASSWORD; RESTIC_PASSWORD="$(openssl rand -hex 24)"
export RESTIC_CACHE_DIR="$work/cache"
trap 'code=$?; [ $code = 0 ] || sudo tail -5 "$work/sshd.log" || true; sudo pkill -F "$work/sshd.pid" 2>/dev/null || true; docker rm -f p2-smb >/dev/null 2>&1 || true; exit $code' EXIT
restic version; rclone version | head -1

start_smb() { sudo tee /etc/samba/smb.conf >/dev/null <<CONF
[global]
  server role = standalone server
  smb ports = 1445
  map to guest = never
[backup]
  path = $work/share
  read only = no
  valid users = $user
CONF
sudo systemctl stop nmbd 2>/dev/null || true; sudo systemctl restart smbd; sleep 2; }
printf '%s\n%s\n' "$secret" "$secret" | sudo smbpasswd -s -a "$user" >/dev/null
sudo chmod o+x "$HOME" /tmp; chmod 755 "$work"; start_smb
rclone config create smb smb host=127.0.0.1 port=1445 user="$user" pass="$secret" --obscure >/dev/null

ssh-keygen -q -t ed25519 -N '' -f host; ssh-keygen -q -t ed25519 -N '' -f client; cp client.pub authorized; chmod 600 authorized
cat > sshd.conf <<CONF
Port 2222
ListenAddress 127.0.0.1
HostKey $work/host
AuthorizedKeysFile $work/authorized
PasswordAuthentication no
StrictModes no
UsePAM yes
PidFile $work/sshd.pid
Subsystem sftp internal-sftp
ForceCommand internal-sftp
CONF
sudo mkdir -p /run/sshd; sudo /usr/sbin/sshd -f "$work/sshd.conf" -E "$work/sshd.log"
echo "[127.0.0.1]:2222 $(cut -d' ' -f1,2 host.pub)" > known
rclone config create nas sftp host=127.0.0.1 port=2222 user="$user" key_file="$work/client" known_hosts_file="$work/known" shell_type=none >/dev/null

for i in $(seq 300); do head -c 1000000 /dev/urandom > "data/file$i"; done
sums() { (cd "$1" && find . -type f -print0 | sort -z | xargs -0 sha256sum); }

for target in "smb:backup/server_a" "nas:$work/sftp/server_a"; do
  name="${target%%:*}"; repo="rclone:$target"
  restic -q -r "$repo" init
  restic -r "$repo" backup data --json | tail -1 | python3 -c 'import json,sys;d=json.load(sys.stdin);print("INFO  first copy, sent MB:",d["data_added"]//10**6)'
  echo change >> data/file1; echo "new $name" > "data/new-$name"
  sent=$(restic -r "$repo" backup data --json | tail -1 | python3 -c 'import json,sys;print(json.load(sys.stdin)["data_added"])')
  [ "$sent" -lt 20000000 ]; pass "$name: the second copy sends only changes ($((sent/1000)) kB of 300 MB)"
  sums data > want; restic -q -r "$repo" restore latest --target "restored-$name"; sums "restored-$name/data" > got; cmp want got
  pass "$name: everything restored is identical"
  restic -q -r "$repo" restore latest --target "one-$name" --include '*/data/file7' --include data/file7
  [ -n "$(find "one-$name" -name file7 -type f)" ]; pass "$name: a single file can be restored"
  restic -q -r "$repo" forget --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune
  count() { restic -r "$repo" snapshots --json | python3 -c 'import json,sys;print(len(json.load(sys.stdin)))'; }
  echo "INFO  copies kept after 7/4/12: $(count) (restic also keeps the oldest one)"
  restic -q -r "$repo" forget --keep-last 1 --prune; [ "$(count)" = 1 ]
  restic -q -r "$repo" check --read-data-subset=10%; pass "$name: old copies removed, the repository is sound"
done

# The link breaks in the middle of a copy.
repo="rclone:smb:backup/server_a"; mkdir more; for i in $(seq 400); do head -c 1000000 /dev/urandom > "more/f$i"; done
RCLONE_BWLIMIT=20M timeout 240 restic -r "$repo" backup more > broken.log 2>&1 & job=$!
sleep 6; sudo systemctl stop smbd; sudo pkill -9 smbd || true
sleep 5; code=0; if kill -0 $job 2>/dev/null; then echo 'INFO  restic keeps trying while the share is away'; fi
start_smb; wait $job || code=$?
echo "INFO  the interrupted copy ended with code $code"
if [ $code != 0 ]; then restic -r "$repo" unlock; fi
restic -q -r "$repo" backup more; restic -q -r "$repo" check; pass 'smb: after a broken link the next copy finishes and the repository is sound'
# A wrong host key must stop the copy.
ssh-keygen -q -t ed25519 -N '' -f other; echo "[127.0.0.1]:2222 $(cut -d' ' -f1,2 other.pub)" > known
if RCLONE_RETRIES=1 RCLONE_LOW_LEVEL_RETRIES=1 timeout 90 restic -r "rclone:nas:$work/sftp/server_a" snapshots > /dev/null 2> wrong.log; then echo 'FAIL  a changed host key was accepted'; exit 1; fi
grep -qiE 'knownhosts|host key|key mismatch' wrong.log || { tail -5 wrong.log; exit 1; }
pass 'nas: a changed SSH key of the server is refused'
echo 'P2 OK'
