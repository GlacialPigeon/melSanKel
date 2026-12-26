#!/usr/bin/env bash
# P9: backups to another device through SFTP, with the real src/backup_targets/sftp.py. The other device is an ordinary OpenSSH server and
# one like a NAS (only SFTP, closed in a folder). Runs in Debian 13 and Ubuntu, because their rclone versions differ.
set -Eeuo pipefail
here="$(cd "$(dirname "$0")/../.." && pwd)"
if [ "${1:-}" != inside ]; then
  trap 'code=$?; [ $code = 0 ] || docker logs --tail 25 p9-open' EXIT
  docker rm -f p9-open p9-nas >/dev/null 2>&1 || true
  docker network create p9 >/dev/null 2>&1 || true
  cat >/tmp/p9-sshd <<'D'
FROM debian:13
RUN apt-get update -q && apt-get install -yq openssh-server >/dev/null && mkdir -p /run/sshd && useradd -m -s /bin/bash backup1 && useradd -M -s /usr/sbin/nologin nas && usermod -p '*' nas && usermod -p '*' backup1 && mkdir -p /srv/nas/volume1/backups /home/backup1/.ssh /etc/ssh/keys && chown nas /srv/nas/volume1/backups
RUN printf 'Subsystem sftp internal-sftp\nPasswordAuthentication no\nAuthorizedKeysFile /etc/ssh/keys/%%u\nMatch User nas\n  ChrootDirectory /srv/nas\n  ForceCommand internal-sftp\n' > /etc/ssh/sshd_config && touch /etc/ssh/keys/nas /etc/ssh/keys/backup1
CMD ["/usr/sbin/sshd","-D","-e","-p","2222"]
D
  docker build -q -t p9 -f /tmp/p9-sshd /tmp >/dev/null
  docker run -d --name p9-open --network p9 p9 >/dev/null
  for image in debian:13 ubuntu:26.04; do
    echo "INFO  == $image"
    docker run --rm --network p9 -v "$here:/src:ro" -v /var/run/docker.sock:/var/run/docker.sock -v "$(command -v docker):/usr/bin/docker:ro" "$image" bash -c \
      'apt-get update -q >/dev/null; apt-get install -yq --no-install-recommends rclone openssh-client python3 python3-yaml age sudo >/dev/null 2>&1; bash /src/dev/experiments/p9_sftp.sh inside'
  done
  docker rm -f p9-open >/dev/null; exit 0
fi
rclone version | head -1; python3 "$here/dev/experiments/p9_sftp.py"
