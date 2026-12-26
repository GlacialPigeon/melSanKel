#!/usr/bin/env bash
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_user
requires core
domain="$(cfg domain.name)"
channel="$(cfg notifications.channel)"
certificate="$(cfg domain.certificate_page)"  # empty when every phone trusts the certificate already
section 'PHONES'
# Names shown to the user.
phone_name() {
  case "$1" in
    iphone) printf 'iPhone' ;;
    android) printf 'Android phone' ;;
    *) printf '%s' "$1" ;;
  esac
}
# The installation is finished here, so an answer of "not now" leads back to this command and not to the installation.
later() {
  _tf blank
  msg 'Continue with:'
  _tf blank
  command_block 'bash install.sh phones'
  exit "${1:-3}"
}
# The listed answers, then the choice.
choose() {
  _tf blank
  printf '%s\n' "$@"
  read_choice "$#" later
  after_prompt
}
tailscale=0
[[ ",$(cfg access.outside)," != *,tailscale,* ]] || tailscale=1
if [[ "$tailscale" == 1 && "$channel" == telegram ]]; then
  msg 'A phone needs Tailscale to reach your services.'
elif [[ "$tailscale" == 1 ]]; then
  msg 'A phone needs Tailscale to reach your services, and ntfy for the alerts.'
else
  reach='A phone in your network reaches your services by itself.'
  [[ -z "$certificate" ]] || reach='A phone in your network needs the certificate and the DNS of this server.'
  [[ "$channel" == telegram ]] || reach+=' For the alerts it needs ntfy.'
  msg "$reach"
fi
msg 'Which phones do you want to connect?'
choose '  [1] iPhone' '  [2] Android' '  [3] Both' '  [4] Not now'
case "$MLSK_CHOICE" in
  1) devices=(iphone) ;;
  2) devices=(android) ;;
  3) devices=(iphone android) ;;
  *) later 0 ;;
esac
# Nothing is remembered: the next phone, also one of the same kind, gets the same instructions.
if [[ "$tailscale" == 1 ]]; then
section 'TAILSCALE ON THE PHONE'
open_steps=('Install Tailscale and sign in with the same account as before' 'Allow the VPN and leave Tailscale on')
checks=('Tailscale is on and signed in with the same account')
else
section 'YOUR SERVICES ON THE PHONE'
open_steps=('Connect the phone to your Wi-Fi')
checks=('It uses your Wi-Fi, not a guest network')
fi
checks+=('The phone has internet, over Wi-Fi or mobile data')
if [[ -n "$certificate" ]]; then
  open_steps+=("Install the certificate from $certificate")
  checks+=('The certificate is installed and trusted')
  [[ "$tailscale" == 1 ]] || checks+=("The DNS server of your Wi-Fi is $(cfg network.host_ip)"
    '  Best: set it in your router, then turn Wi-Fi off and on'
    '  iPhone: Settings > Wi-Fi > (i) > Configure DNS > Manual'
    '  Android: Wi-Fi network > IP settings > Static > DNS 1')
fi
number=0
for line in "${open_steps[@]}" 'Open this address:'; do printf '  %s. %s\n' "$((++number))" "$line"; done | terminal_text
_tf address "https://vault.$domain"
[[ "$tailscale" == 0 ]] || msg 'It also works on Wi-Fi. Turn Wi-Fi off once, to be sure that Tailscale works.'
# What a person can put right is tried again here: an answer of "no" never ends the command (rule 12).
while true; do
  choose '  [1] It opens, continue' '  [2] It does not open' '  [3] Not now'
  case "$MLSK_CHOICE" in
    1) break ;;
    3) later ;;
  esac
  _tf blank
  { printf '  Check on the phone:\n'; printf '    %s\n' "${checks[@]}"; } | terminal_text
done
if [[ "$channel" == telegram ]]; then
  for device in "${devices[@]}"; do ok "Your $(phone_name "$device") is connected"; done
  exit 0
fi
value(){ python3 - "$LAB_DIR/ntfy/.env" "$1" "$ROOT" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[3]+'/src')
from catalogue import read_env
print(read_env(Path(sys.argv[1]))[sys.argv[2]])
PY
}
user="$(value NTFY_READER_USER)"
background=''
[[ " ${devices[*]} " != *' android '* ]] || background=', on Android also background activity'
# The two apps have another name for the same page.
users='Users'
case "${devices[*]}" in
  android) users='Manage users' ;;
  *android*) users='Users (Android: Manage users)' ;;
esac
section 'NTFY ON THE PHONE'
terminal_text <<TXT
  1. Install ntfy and allow notifications$background
  2. In Settings > Default server, enter:

    https://ntfy.$domain

  3. In Settings > $users, add a user:

    Server      https://ntfy.$domain
    Username    $user
    Password    in Vaultwarden, entry "ntfy (phones)"

  4. Subscribe to these topics:

    lab-alerts  what needs attention
    lab-info    updates and other news (optional)
TXT
choose '  [1] Send a test message' '  [2] Not now'
[[ "$MLSK_CHOICE" == 1 ]] || later
# The command says itself why it could not send.
send_test() {
  until mlsk ntfy-test; do
    choose '  [1] Try again' '  [2] Not now'
    [[ "$MLSK_CHOICE" == 1 ]] || later
  done
}
send_test
skipped=()
for device in "${devices[@]}"; do
  name="$(phone_name "$device")"
  while true; do
    _tf blank
    msg "Did the test message arrive on your $name?"
    choose '  [1] Yes' '  [2] No'
    if [[ "$MLSK_CHOICE" == 1 ]]; then
      ok "Your $name is connected"
      _tf blank
      if [[ "$device" == android ]]; then
        msg 'Do Not Disturb can hold back critical alerts. To let them through, open the notification settings of the ntfy app, choose the channel with the highest priority and turn on "Override Do Not Disturb".'
      else
        msg 'A Focus can hold back critical alerts. Allow ntfy in your Focus.'
      fi
      break
    fi
    _tf blank
    terminal_text <<TXT
  Check on the phone:
    $([[ "$tailscale" == 1 ]] && printf 'Tailscale is on' || printf 'It uses your Wi-Fi')
    Default server is https://ntfy.$domain
    User $user has the password from Vaultwarden, entry "ntfy (phones)"
    You are subscribed to lab-alerts
TXT
    [[ "$device" != android ]] || msg '    The app may run in the background'
    choose '  [1] Send it again' '  [2] Skip this phone'
    if [[ "$MLSK_CHOICE" == 2 ]]; then
      skipped+=("$name")
      break
    fi
    send_test
  done
done
if ((${#skipped[@]})); then
  _tf blank
  if ((${#skipped[@]} == 1)); then
    _tf status warning "Your ${skipped[0]} is not connected yet. When it is ready:"
  else
    _tf status warning "Your ${skipped[0]} and your ${skipped[1]} are not connected yet. When they are ready:"
  fi
  _tf blank
  command_block 'bash install.sh phones'
  exit 3
fi
