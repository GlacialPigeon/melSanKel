#!/usr/bin/env bash
# P8: Mailpit passes mail on to a real mail server (Postfix with a password and TLS), and that one to a second Mailpit, where it can be read.
# Which recipients leave, what the sender looks like, what happens when the mail server is down, refuses the password or the sender, and
# whether Mailpit starts with empty relay settings (mail not turned on).
set -Eeuo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"; chmod 755 "$work"; cd "$work"
trap 'code=$?; [ $code = 0 ] || { docker logs --tail 40 p8-postfix; docker logs --tail 30 p8-mailpit; }; docker rm -f p8-postfix p8-mailpit p8-sink p8-empty >/dev/null 2>&1 || true; exit $code' EXIT
ok() { echo "OK    $*"; }
docker network create p8 >/dev/null
openssl req -x509 -newkey rsa:2048 -nodes -days 5 -keyout tls.key -out tls.crt -subj /CN=p8-postfix -addext 'subjectAltName=DNS:p8-postfix,DNS:localhost' 2>/dev/null
chmod 644 tls.key tls.crt
docker run -d --name p8-sink --network p8 -p 127.0.0.1:8026:8025 axllent/mailpit:latest >/dev/null
docker run -d --name p8-postfix --network p8 -p 127.0.0.1:5587:587 -v "$work:/certs:ro" -e RELAYHOST='[p8-sink]:1025' -e SMTPD_SASL_USERS='sender@example.com:only-for-this-test' \
  -e ALLOW_EMPTY_SENDER_DOMAINS=true -e POSTFIX_smtpd_sender_restrictions='check_sender_access inline:{example.com=OK}, reject' -e POSTFIX_smtpd_recipient_restrictions='permit_sasl_authenticated, reject' -e POSTFIX_smtpd_tls_cert_file=/certs/tls.crt -e POSTFIX_smtpd_tls_key_file=/certs/tls.key -e POSTFIX_smtpd_tls_security_level=may \
  -e POSTFIX_smtp_tls_security_level=none -e POSTFIX_mynetworks=127.0.0.0/8 boky/postfix:latest >/dev/null
settings() { printf '%s\n' "MP_SMTP_RELAY_HOST=$1" MP_SMTP_RELAY_PORT=587 MP_SMTP_RELAY_STARTTLS=true MP_SMTP_RELAY_TLS=false MP_SMTP_RELAY_AUTH=plain MP_SMTP_RELAY_USERNAME=sender@example.com \
  "MP_SMTP_RELAY_PASSWORD=$2" 'MP_SMTP_RELAY_MATCHING=(?i)^(ana@example\.org|bor\+x@example\.org)$' "MP_SMTP_RELAY_FWD_SMTP_ERRORS=$3" SSL_CERT_FILE=/certs/tls.crt MP_SMTP_RELAY_ALL=false; }
mailpit() { docker rm -f p8-mailpit >/dev/null 2>&1 || true; settings "$@" >env
  docker run -d --name p8-mailpit --network p8 -p 127.0.0.1:8025:8025 -p 127.0.0.1:1025:1025 -v "$work:/certs:ro" --env-file env axllent/mailpit:latest >/dev/null
  for _ in $(seq 30); do curl -fs http://127.0.0.1:8025/api/v1/info >/dev/null 2>&1 && return; sleep 1; done; docker logs p8-mailpit; return 1; }
send() { python3 - "$@" <<'PY'
import smtplib, sys
from email.message import EmailMessage
sender, *to = sys.argv[1:]
m = EmailMessage(); m['From'] = f'melSanKel <{sender}>'; m['To'] = ', '.join(to); m['Subject'] = 'p8'; m['Message-ID'] = '<p8@example.com>'; m.set_content('hello')
try:
    with smtplib.SMTP('127.0.0.1', 1025, timeout=40) as s: print('accepted', s.send_message(m))
except smtplib.SMTPException as e: print('refused', type(e).__name__, getattr(e, 'smtp_code', ''), getattr(e, 'smtp_error', '') or e)
PY
}
count() { curl -fs "http://127.0.0.1:$1/api/v1/messages" | jq .total; }
clear_all() { curl -fs -X DELETE http://127.0.0.1:8026/api/v1/messages >/dev/null; }
arrived() { for _ in $(seq 20); do [ "$(count 8026)" -ge "$1" ] && return 0; sleep 1; done; return 1; }

docker run -d --name p8-empty -e MP_SMTP_RELAY_HOST= -e MP_SMTP_RELAY_PORT= -e MP_SMTP_RELAY_STARTTLS= -e MP_SMTP_RELAY_TLS= -e MP_SMTP_RELAY_AUTH= -e MP_SMTP_RELAY_USERNAME= -e MP_SMTP_RELAY_PASSWORD= \
  -e MP_SMTP_RELAY_MATCHING= -e MP_SMTP_RELAY_FWD_SMTP_ERRORS= -e MP_SMTP_RELAY_ALL=false axllent/mailpit:latest >/dev/null; sleep 4
[ "$(docker inspect -f '{{.State.Running}}' p8-empty)" = true ] && ok 'empty settings: Mailpit starts' || { echo 'INFO  empty settings: Mailpit does not start'; docker logs p8-empty | tail -3; }

for _ in $(seq 60); do docker exec p8-postfix postfix status >/dev/null 2>&1 && break; sleep 1; done; sleep 3
mailpit p8-postfix only-for-this-test false
echo "INFO  $(curl -fs http://127.0.0.1:8025/api/v1/info | jq -r .Version)"
send noreply@example.com ANA@example.org stranger@example.org
arrived 1; ok 'mail passed on'
message="$(curl -fs http://127.0.0.1:8026/api/v1/messages | jq -r '.messages[0].ID')"
curl -fs "http://127.0.0.1:8026/api/v1/message/$message" | jq -c '{From,To,Cc,Bcc,ReturnPath,MessageID}'
curl -fs "http://127.0.0.1:8026/api/v1/message/$message/headers" | jq -c '{Received,"X-Original-From"}' | cut -c1-600
sleep 3; [ "$(count 8026)" = 1 ]; docker exec p8-postfix sh -c 'grep -h "to=<" /var/log/mail* 2>/dev/null' || docker logs p8-postfix 2>&1 | grep 'to=<' || true
clear_all; before="$(count 8025)"; send noreply@example.com stranger@example.org; sleep 5
[ "$(count 8026)" = 0 ] && [ "$(count 8025)" = $((before+1)) ]; ok 'a stranger gets nothing, the mail stays in Mailpit'
send noreply@example.com 'bor+x@example.org' ; arrived 1; ok 'an address with a plus'
for forward in false true; do
  echo "INFO  errors go back to the service: $forward"
  mailpit p8-postfix wrong-password "$forward"; echo -n 'INFO  wrong password: '; send noreply@example.com ana@example.org; echo "INFO  kept: $(count 8025)"; docker logs p8-mailpit 2>&1 | tail -2
  mailpit p8-postfix only-for-this-test "$forward"; echo -n 'INFO  sender refused: '; send noreply@other.example ana@example.org; echo "INFO  kept: $(count 8025)"; docker logs p8-mailpit 2>&1 | tail -2
  mailpit nowhere.invalid only-for-this-test "$forward"; echo -n 'INFO  no server: '; send noreply@example.com ana@example.org stranger@example.org; echo "INFO  kept: $(count 8025)"; docker logs p8-mailpit 2>&1 | tail -2
done
echo 'INFO  the same with melSanKel'; clear_all
SSL_CERT_FILE="$work/tls.crt" python3 "$here/p8_mail.py" try
arrived 1; [ "$(count 8026)" = 1 ]; ok 'only the right settings send the test message'; clear_all
docker rm -f p8-mailpit >/dev/null
python3 "$here/p8_mail.py" write "$work/stacks"
docker network create mlsk_lab >/dev/null; docker network connect mlsk_lab p8-postfix
printf 'services:\n  app:\n    volumes: ["%s:/certs:ro"]\n    environment: {SSL_CERT_FILE: /certs/tls.crt}\n' "$work" >stacks/mailpit/compose.override.yaml
sudo chown -R "$(id -u)" stacks; chmod -R a+rwX stacks/mailpit/data
docker image inspect axllent/mailpit:latest -f '{{json .Config.Healthcheck}}'
for round in 1 2 3 4 5 6; do
  (cd stacks/mailpit && docker compose -f compose.yaml -f compose.override.yaml up -d --wait --force-recreate 2>&1 | tail -1) && state=ok || state=failed
  echo "INFO  start $round: $state"
  [ "$state" = ok ] || { docker inspect mlsk-mailpit -f '{{json .State}}' | cut -c1-1500; docker logs mlsk-mailpit 2>&1 | tail -8; ls -la stacks/mailpit stacks/mailpit/data; }
done
[ "$state" = ok ]
port="$(docker port mlsk-mailpit 1025/tcp | head -1 | sed 's/.*://')"
docker exec mlsk-mailpit printenv MP_SMTP_RELAY_MATCHING
send2() { python3 -c "
import smtplib,sys
with smtplib.SMTP('127.0.0.1', $port) as s: print(s.sendmail('noreply@example.com', sys.argv[1:], 'From: noreply@example.com\r\nSubject: p8\r\n\r\nx'))" "$@"; }
send2 ana@example.org stranger@example.org; arrived 1; send2 "O'dd\$1@example.org"; arrived 2; send2 stranger@example.org; sleep 4
[ "$(count 8026)" = 2 ]; ok 'the files that melSanKel writes: the people on the list get their mail, nobody else'
docker rm -f mlsk-mailpit >/dev/null
