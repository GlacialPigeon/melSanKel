# melSanKel Changelog

Releases are tagged `vMAJOR.MINOR.PATCH`. Until 1.0.0 they are test releases (0.x): nothing is promised to work with an earlier one. From 1.0.0 every stored format has a number and a change of a format comes with a migration. The way a release is made is in `dev/release.md`.

## [0.1.0] - unreleased

The first test release: everything below the line "Development history" is in it. What the owner agreed before it (`dev/plan/pre-release-plan.md`):

- **Disks**: melSanKel no longer formats, partitions or mounts a disk (`confirm_erase` is gone). One list of the disks that are ready, for the data, UrBackup and the backups of the server, and what is missing on the others.
- **Plugins**: a new provider, core service, notification channel, backup destination or Telegram command is one new file (`dev/plugins.md`).
- **Answers file**: `bash install.sh --answers FILE`, `--apps DIR`, `--check`, `--plan` (`docs/answers.md`).
- **Checks and warnings**: space, IPv6, a changed address and the firewall are warnings, not blocks.
- **Applications**: a backup that stops one application at a time, per-application backup choices, a restore that keeps the files and the state of the applications, selftest rows for them.
- **Telegram and ntfy**: every command is a file in `src/bot_commands/`; reading, actions and a separate dangerous tier; `/mute`, `/history`, weekly summary on Sunday 09:00, a link and the matching Telegram command in every ntfy message, `sudo mlsk ntfy-rotate`.
- **Backups**: the newest copy of every destination is read back every 7 days, and a restore test is asked for every 90 days (`sudo mlsk backup verify`).
- **Versions**: `mlsk version`, `mlsk self-update`, the notice of a new release, the register of stored formats (`src/formats.py`) and the migrations (`src/migrations.py`).
- **After a power cut**: `melsankel-boot.service` starts Pi-hole first, waits until it answers, then the other services in order and the applications you left running. One message says whether the shutdown was clean or the power was lost, and which services did not start.
- **Logs**: `operations.log` and the installation logs of the clone are rotated at 5 MiB (three copies are kept).
- **Vaultwarden account**: step 8 checks that your account exists before it closes registration, and a failed sign-in says how to open registration again.
- **A backup folder per server**: every destination, local too, has a folder of this server alone (`melSanKel_backups/HOSTNAME_ID`), so retention and `rotate-key` never delete the copies of another server or of an earlier installation.
- **Recovery key**: it is shown on a separate screen that closes after you confirm it, so it does not stay in the terminal history.
- **Maintenance lock**: a command or a bot action that meets the five-minute host checks waits for them instead of being refused.
- **Refresh**: `refresh-cli` also restarts the Telegram bot, so it runs the new version.
- **Selftest**: an open warning of the host checks is shown as `WARNING`; only a critical one is a `FAIL`.
- **Backup settings**: `Run a backup now` at the end of `mlsk backup configure` starts the backup instead of only printing the command.
- **Restore on a new disk**: after a restore on a newly installed system the backups keep running. Before, they were refused because the restored settings named the old disk.
- **Host checks**: a weak power supply and heat are two separate checks on a Raspberry Pi, each with its own message and advice.
- **Telegram bot**: a refused action says what it waits for, the action the bot still does or an operation on the device.
- **Telegram bot**: a connection lost right after a confirmation no longer blocks every later action, and the result of an action is sent again when Telegram does not answer.
- **Restore of applications**: Docker volumes and folders outside an application are restored (before, one of them made the whole backup impossible to restore), images are downloaded in the versions of the backup, an application that cannot start no longer undoes the restore, and the Telegram bot is on again when it was on.
- **RESTORE.txt**: every backup writes a readable note next to the archives, on every destination: what must be the same on the new device and the commands of a restore. It holds no key and no password.
- **Samba by name**: a share can be given by the Windows name of its computer (`\\COMPUTER\Backup`). melSanKel finds its address and follows it when it changes.
- **Restore on a new device**: `bash install.sh restore` sets up a clean system from a backup on a Samba share or in a file. It asks only for the recovery key, the way the address is kept and the Tailscale sign-in; no installation, domain token, certificate or account is needed first.
- **Backups that do not arrive**: the reason is shown in the terminal, in the message and in `mlsk watch` (computer off, login refused, share gone, Tailscale off). A new or restored device is no longer told that a copy is damaged before its first backup, and a restore offers that backup at the end.
- **Deleted backup folder**: when the folder of the backups is gone on the share, the next backup makes it again instead of failing.
- **Kept applications**: after a removal that keeps the folders of your applications, the result is `COMPLETE` and `bash install.sh reset` works.
- **Removal over Tailscale**: the refusal explains that the connection to the local address of the server also runs through Tailscale while it is on.
- **Split DNS check**: step 5 reads back from Tailscale whether Split DNS points to this server, instead of only trusting the confirmation.
- **Vaultwarden sign-in**: a wrong email address or master password is asked again, up to three times, instead of stopping the installation.
- **Pause**: Ctrl+C at a question of the installation shows one notice instead of two.
- **Backup of your applications**: an application with a named Docker volume, one that was removed but kept, or one with an image built on the server no longer stops the whole backup.
- **Backup preview**: an application that does not run is listed as only copied, without a time away.
- **`mlsk app list`**: a table with the state and the address of your applications; `--json` prints the data as before.
- **Commands**: `mlsk help COMMAND` and `mlsk help TOPIC`, tab completion in bash (commands, options, service names), `NO_COLOR` switches colours off, commands for advanced users (`mlsk help advanced`) are no longer in the main list.
- **Backup destinations**: Google Drive is no longer a destination (the shared rclone access is limited by Google, and a personal client needs a Google Cloud project). A local folder and a Samba share remain.
- **Your own server address**: when melSanKel sets the address, you can enter another one than the one from the router. An address that is in use, or that the router can give to another device, is said at the question.
- **Network without DHCP**: the question about a reservation in the router is not asked.
- **Containers and NetworkManager**: NetworkManager leaves the network interfaces of the containers alone.
- **Right after a start**: `mlsk doctor` and `mlsk selftest` say that the services need a moment, instead of reporting faults.
- **Telegram**: connecting the bot survives a dropped connection, and its token is hidden in every form in logs and reports.
- **The state of the server**: `mlsk status` shows services, disk, backup and updates on one page, and `--json` gives the same to another program (`docs/status.md`).
- **A disk that fills**: the checks of the server warn two weeks before the disk would be full.
- **What was changed**: `~/melSanKel-changes.txt` lists every program, file, port and permission that the installation changed, and why (`sudo mlsk changes`).
- **Repository**: `SECURITY.md`, `LICENSE` (PolyForm Shield 1.0.0), `CONTRIBUTING.md`, issue and pull request templates.

## Development history (before the first release)

## App Manager

Applications you add yourself now behave like the core services.

- **Wizard (`mlsk app wizard`)**: the main entry is a folder you prepare (`compose.yaml`, `.env`, configuration files). The wizard only adds the melSanKel parts; your files are never changed. Image mode stays for simple applications. The wizard lists dependency findings for your agreement, asks which integrations to use and offers to prepare and deploy right away on a terminal.
- **States**: `saved` -> `prepared` -> `deployed`. Registry `_lab/user-apps.json`, drafts in `_lab/app-drafts/`, operation journals in `_lab/app-transactions/`.
- **`mlsk app deploy SLUG`**: starts the application, adds its proxy host and certificate, Homepage entry and Uptime Kuma monitor, and checks DNS. If a step fails, everything the journal says was created is undone. `mlsk app recover SLUG` finishes an interrupted undo.
- **`mlsk app remove SLUG [--delete-data]`**: without the option the folder, data and registry entry stay (state returns to `prepared`); with it the folder and Docker volumes are deleted after you type the application name.
- **Managed layer `compose.melsankel.yaml`**: image, labels, `wud.compose.file` and the web service on the `mlsk_lab` network come after your overrides, so What's Up Docker updates the application and the project is started as `mlsk-<slug>`.
- **Like a core service**: `mlsk list/status/start/stop/restart/doctor/watch`, Telegram `/services`, `/restart`, `/update`, Uptime Kuma up/down notices, WUD update notices and lifecycle notices. An application without a web address is watched by `mlsk watch` (ntfy/Telegram) and has no Kuma monitor. What was running stays running after a restart of the device (`_lab/app-intent.json`).
- **Backup and uninstall**: user applications are part of the same backup (folders, registry, drafts, journals). The uninstall preview says what happens to them.
- Tests: `test_app_engine`, `test_app_engine_host`, `test_app_managed_layer`, `test_app_folder`, `test_app_parity`, `test_app_watch`, `test_app_runtime_health`, `test_app_uninstall`, `test_app_core_consumers`, `test_app_transaction`, `test_homepage_remove`, `test_app_wizard`.

## Telegram bot

No compatibility with earlier installations.

### 11: connecting Telegram, `mlsk telegram ...`, the bot

- **One-time code (T2)**: `mlsk telegram setup` asks for the bot token and shows `https://t.me/<bot>?start=<code>`. Only the private chat that sends `/start <code>` within ten minutes becomes the owner; its user id and chat id are saved. There is no list of chats to choose from, so a stranger who wrote to the bot first cannot be picked by mistake. Everything strangers sent is confirmed and dropped. A bot name nobody can guess is suggested (T3); BotFather steps include `/setjoingroups` Disable and `/revoke`.
- **Webhook and service (T5)**: a webhook that blocks `getUpdates` is found and removed (with a line saying so). A running bot service is stopped while the code is read and started again afterwards.
- **`sudo mlsk telegram rotate` (T4)**: a new token for the same bot, checked with `getMe` and a message to the saved chat before anything is written, then written to the four places: the saved connection, What's Up Docker, the Uptime Kuma notification (updated by id, not added again) and the bot service. The token is never printed.
- **The bot (21, 42)**: a system service `melsankel-telegram.service` (not a container, so it answers during a backup), long polling, outgoing connections only, no port, no webhook. Only the saved user in the saved private chat is answered; everybody else gets nothing, not even an error. At most 10 commands per minute. One table (`COMMANDS`) makes the menu in Telegram (`setMyCommands`), `/help` and the dispatch.
- **Reading commands**: `/help`, `/status`, `/services`, `/alerts`, `/backup`, `/disk`, `/cert`, `/updates`. `/status` also shows when the host checks last ran and when the last message was sent.
- **Actions, off by default**: `/backup_now`, `/restart`, `/update`. `sudo mlsk telegram bot actions enable` turns them on (the menu then lists them). Each one asks first with buttons; the button carries a one-time code that is valid for 60 seconds, belongs to the person and to that action. A major update needs a second button, "I understand, update". Actions are refused while a backup or another maintenance operation holds `operation.lock`. They run as `mlsk` subprocesses with a fixed list of arguments; nothing the user types reaches a shell.
- **`mlsk telegram bot enable|disable|status`, `bot actions enable|disable`**; `mlsk doctor` has a Telegram row when the bot is on; `mlsk selftest` has the area `Telegram` (SKIPPED while the bot is off). `mlsk uninstall` stops, disables and removes the unit (only when the installation created it). The backup inventory includes the bot's and the watch settings.
- **What's Up Docker updates itself (44.3.4)**: `/update` of WUD triggers the update through the WUD API, waits up to 15 minutes and tells what happened: `WUD updated A → B` or `WUD update failed, rolled back to X` with `docker logs wud-self-update`. The state is in `_lab/wud-selfupdate.json`; whoever sees the change first (the bot, or `mlsk watch`) sends the notice once. `mlsk watch` has a 17th reading for this.
- **Rename**: `mlsk telegram-setup` is `mlsk telegram setup` (`mlsk telegram` takes `setup`, `rotate`, `bot ...`); `mlsk internal telegram-bot` is the hidden entry of the service.
- Tests: new `dev/tests/test_telegram.py` (code, strangers, webhook, expiry, service stop and start, token never printed, rotate in four places, every command, buttons, expiry, the two-step major update, busy, failing action, the loop and its outage log, WUD notice, uninstall, selftest).

### Fix found in the test on an Ubuntu VM: Pi-hole must resolve public names

- On a virtual network that lets DNS pass only to its own gateway, `9.9.9.9` never answered. Pi-hole could resolve its own names (the check in step 4 passed), but no public name, so NPM could not install the DuckDNS plugin from `pypi.org` and step 6 ended in `HTTP 500`.
- `src/dns_upstream.py`: step 4 (`repair`) asks Pi-hole for a public name; when that fails and the DNS server of the network answers, Pi-hole is switched to it with `mlsk config set dns.upstream` and checked again. Step 6 (`check`) changes nothing and stops before the token prompt with the exact command. The device itself and loopback addresses are never used as a source. Test: `dev/tests/test_dns_upstream.py`.

- **Uptime Kuma login on a slow machine (step 7)**: Kuma 2 did not announce the login within 20 seconds on the VM, so the account was created but the login failed (`Uptime Kuma did not ask for a login`), and on `continue` the installer asked the owner for a username and password that it had saved itself. Now the login request is also tried when the announcement does not come (after 15 s), and the connection is renewed twice; `login_check` tells 'refused' (wrong password) from 'silent' (no answer), and when the saved account exists and Kuma is silent the installer retries after 10 s and then stops with `Uptime Kuma does not answer a login (the account exists, its password is saved). Check: mlsk logs uptime-kuma, then resume: bash install.sh continue` instead of asking for a password. Tests in `dev/tests/test_kuma_api.py` and `dev/tests/test_duckdns.py`.

- **Monitor check in step 7**: `wud` failed with `Uptime Kuma monitoring could not be verified` because the check ran once, before AutoKuma had created the monitor, and waited only for the login announcement. Now the check asks again every 10 seconds for up to 150 seconds, sends the login after 5 seconds even without the announcement, and a final failure says `AutoKuma may still be starting; check: mlsk logs autokuma`. Test: `dev/tests/test_monitor_verify.py`.

- **Latest mode and Uptime Kuma**: the `latest` tag of Uptime Kuma on Docker Hub is still version 1 (found on a test VM: 1.23.17), while AutoKuma and the monitors need version 2, so every monitor failed with `table monitor has no column named conditions`. In Latest mode Kuma now uses `louislam/uptime-kuma:2`; all other images keep `:latest` (`core_images.LATEST_TAG`). Verified mode is unchanged (pins are not touched). Test: `dev/tests/test_image_mode.py`.

- **Snapshot comparison on Ubuntu**: the time stamps of the daily apt jobs and the state file of snapd are no longer listed as differences; a new snap still is. Test: `dev/tests/test_snapshot.py`.

- **Uninstall advice for the router**: with a static address set by melSanKel it no longer tells you to remove a DHCP reservation that was never needed. Test: `dev/tests/test_uninstall_confirm.py`.

- **Uninstall at the device itself removes everything** (found by reading the code, tests on the VMs used SSH): without an SSH address the way in was unknown, so after the services were gone all packages stayed, Docker and Tailscale included. The login is now also read from systemd-logind (`loginctl`), which survives `sudo`: a login at the device or in the console of a virtual machine removes everything, a remote one is judged by its address. When the path stays unknown (for example an old `tmux`) and Tailscale would be removed, the removal stops before the first change and offers `--over-tailscale`. Test: `dev/tests/test_rollback_host.py`.

- **Uninstall preview**: it lists the packages that are removed by name and the host files that stay because they were changed, instead of `Journal records for manual review: 32`, which counted packages and folders that the removal handles by itself. Containers, images and volumes of the applications you added are no longer called `Not created by melSanKel`. Test: `dev/tests/test_uninstall_confirm.py`.

- **`mlsk app remove` also deletes the monitor in Uptime Kuma** (found on an Ubuntu 26.04 VM): the monitor stayed paused, and its file made the next `mlsk app deploy` stop with `A monitor file for NAME already exists`. The next deploy makes a new monitor, so the history of the old one is gone. Test: `dev/tests/test_app_engine.py`.

- **`mlsk app list` without sudo ended in `Permission denied`** (found on an Ubuntu 26.04 VM): `user-apps.json` and `app-intent.json` were written by root for root only. With an unreadable `app-intent.json`, `mlsk stop NAME` of the owner would also have forgotten every other application that should run, so it would not start after a reboot. The monitor file of an app was also closed to the owner, so `mlsk stop NAME` stopped the app and then failed. These files now belong to the owner of their folder, and a list that cannot be read is never written again. Test: `dev/tests/test_app_files_owner.py`.

- **App commands are written with sudo**: `mlsk app apply`, `deploy`, `remove`, `recover` and `adopt` need root, but the help and the hints showed them without `sudo`. Test: `dev/tests/test_app_commands_sudo.py`.

- **`mlsk telegram bot status` without sudo said that the bot is off** (found on an Ubuntu 26.04 VM): only root could read `telegram-bot.json`, and an unreadable file counted as off, also for `mlsk doctor` of the owner. The file holds three switches and no secret, so it is now readable by everybody and written only by root. Test: `dev/tests/test_telegram.py`.

- **Coloured lines keep their indentation**: a coloured line that wraps (the Pi-hole warning of `uninstall --dry-run`) continued at the left edge, because the colour code hid the spaces before the text. Test: `dev/tests/test_output_helpers.py`.

- **Sleep warning on Ubuntu Server** (found on an Ubuntu 26.04 VM): the server was taken for a desktop edition, because Ubuntu Server also starts `graphical.target` by default, and so does Debian without a desktop. A desktop is now recognised only when it has a login screen too (`display-manager.service`). Test: `dev/tests/test_watch_checks_phase3.py`.

- **Static address: a minimal Ubuntu Server has no `ping`** (found on an Ubuntu 26.04 VM): step 5 wrote the static address, could not run `ping` to check the router (`No such file or directory: 'ping'`) and undid the change. Without `ping` the router is now checked with ARP: the entry known so far is dropped, one empty packet is sent, and the router must answer with its hardware address. With `ping` nothing changes. Test: `dev/tests/test_static_ip.py`.

- **Static address on Ubuntu Server**: `/etc/netplan/00-installer-config.yaml` is readable only by root and the settings run as the user, so the system was never recognised and the owner was always told to reserve the address in the router. A netplan file that cannot be read is now read with `sudo cat` (without a question when sudo is remembered, with the password prompt when somebody is at the terminal, and `Reading the network settings needs the administrator password.` before it); if that fails nothing is guessed, as before. Test: `dev/tests/test_static_ip.py`.

- **Telegram setup: a hiccup does not end the wait**: while the installer waits up to ten minutes for the Start press, a failed `getUpdates` (no DNS for a moment, a timeout, HTTP 409 or 429) no longer aborts the setup. The request is repeated every 3 seconds (the wait Telegram asks for in a 429 is kept), the owner sees one line (`Telegram did not answer (...). Trying again...`), and only a failure that lasts 60 seconds stops with the error. The final call that confirms the queue is only a courtesy and its failure is ignored. The error text now holds the HTTP code or the reason (`Telegram request failed (HTTP 409)` / `(Temporary failure in name resolution)`), never the token. **The cause of the first failure on the VM is not confirmed.** Test: `dev/tests/test_telegram.py`.
- **CI**: the check of the certificate reading failed in GitHub Actions because the runner is not root while the test host used the real user (it passed in the sandbox as root); the test host now has its own `root_user` flag. The job `supported-systems (debian:13)` (not blocking) failed for a long time in `dev/tests/test_prepare_storage.py`: the slim Debian container has no `mkfs.ext4`; `e2fsprogs` is installed with the other tools there.
- **`mlsk watch` as the owner: a false certificate warning, and a wrong command in its text**: the certificate files of Nginx Proxy Manager belong to root, so `mlsk watch` / `mlsk doctor` run by the owner found none and warned `The certificate is missing or cannot be read`, while HTTPS worked. Now, when the files cannot be found and the user is not root, the reading is `skipped` (`the certificate files can be read only by root. Run: sudo mlsk watch`). The text of the real warning pointed to `mlsk cert`, which does not exist; it says `mlsk cert-check` (the rename `cert-check` → `cert` of 35 is not done). **Confirmed on the Pi (5. 11. 2026):** `sudo mlsk watch` shows `OK ... expires in 90 days`, `mlsk watch` as the owner shows `SKIPPED`, and `mlsk cert-check` shows the same date. Test: `dev/tests/test_watch.py`.
- **A Pi 4 booting from a USB SSD: the system disk dropped out during step 2** (twice, also on a clean OS; the SSD itself is healthy): right after `Setting up smartmontools` the root file system turned read-only (`dpkg: Read-only file system`, then `Input/output error`, `Bus error`, programs gone). Most likely cause (not proven by a log of the bridge, but step 2 passes on the same Pi with the change below): the package starts `smartd` at once, which sends SMART commands to every disk, and some USB-SATA bridges stop answering them. Two changes: (1) step 2 installs the base packages with `/usr/sbin/policy-rc.d` answering 101, so no service of them starts while they are installed (the file is created only when none exists, and is removed right after the install, also when it fails); the existing `systemctl disable --now smartmontools` came too late, after the start. (2) `mlsk watch` no longer sends SMART commands to a disk on a USB bridge (`lsblk -dno TRAN` is `usb`); it shows `skipped` with the reason. The new setting `smart.usb` (`on`/`off`, default `off`) allows it: `sudo mlsk config set smart.usb on`. SD cards and SATA/NVMe disks are read as before. **Tried on the Pi 4 with the USB SSD: step 2 now passes (5. 11. 2026).** The same bridge was asked once by hand (5. 11. 2026, a FANTEC NVMe31 with an ASMedia ASM2362 and a Dahua C900 NVMe SSD): `smartctl -d sntasmedia` read the identity of the disk, but `Read NVMe SMART/Health Information failed: Connection timed out`, and the disk stayed up. So SMART is not available through this bridge, `smart.usb` stays `off`, and no NVMe-over-USB mode (`sntasmedia`, `sntjmicron`, `sntrealtek`) is added: with `smart.usb on` `mlsk watch` would only wait for a timeout. Test: `dev/tests/test_watch.py`.
- **Static address: ifupdown (Debian Server)**: Debian installed without a desktop (and the Hyper-V Debian image) uses `ifupdown`: `/etc/network/interfaces` with `iface eth0 inet dhcp`, no NetworkManager, no netplan, networkd off. The wizard only offered the router reservation there. Now melSanKel also fixes the address with ifupdown when the interface has exactly one IPv4 stanza, it is `inet dhcp`, it has no options of its own, and the file is not written by cloud-init (any other case still offers the router only). Unlike the other systems this edits an existing file: the one `iface <if> inet dhcp` line is replaced by `inet static` with `address`, `gateway` and `dns-nameservers` (a comment keeps the old line), the old file is kept in the journal (uninstall puts it back, and leaves it alone when the owner edited it later) and in `/run/melsankel-interfaces.orig` for the safety timer. Order: the safety timer is armed, `ifdown` runs with the old stanza (the new text would not stop `dhclient`), the file is replaced with its old mode, `ifup`, the address and the router are checked; on any failure the old file, `ifdown --force`, `ip addr flush` and `ifup` bring DHCP back. `dns-nameservers` only counts when `resolvconf` is installed. Without it the DHCP client empties `/etc/resolv.conf` when `ifdown` stops it (found on a Debian VM: `dhcpcd` left only its header, and the server could not resolve any name, so Telegram setup failed with `Temporary failure in name resolution`). So the file is kept in the journal before `ifdown`, and when it has no `nameserver` line after `ifup`, the servers of the plan (the ones the server had) are added after the lines that are there; a link (systemd-resolved) or a missing file is not touched. A failed attempt puts the file back. The programs `ifup`, `ifdown` (and `netplan`) are also searched in `/usr/sbin` and `/sbin`: on Debian they are not in the PATH of a normal user, and the settings run as the owner. **This is the suspected reason why the first try on a Debian VM still offered the router only; it is not confirmed** (the owner's diagnostic output is awaited). **Not yet tried on a device** (step 11.47a). Test: `dev/tests/test_static_ip.py`.
- **Static address: the netplan file of Subiquity**: Ubuntu Server written by its installer (Hyper-V and many VMs) describes the card as `eth0` with `match: {macaddress: ...}` and `set-name: eth0`. Any `match` made the system unsupported. Such an entry is now accepted when the id is the interface name, the `match` holds only the MAC address of this interface, and `set-name` (if present) is the interface name; every other `match`, another id or a second card is still not guessed. Our file is merged into it by id, as with a plain entry. **Not yet tried on a device** (`netplan apply` on a real Ubuntu Server: step 11.47). Test: `dev/tests/test_static_ip.py`.

### Deviations from the review document (11)

- The unit has `NoNewPrivileges`, `PrivateTmp` and `ProtectSystem=full` but **no `ProtectHome` (42.5)**, because `/backup_now` runs `mlsk backup now`, which writes to the backup folder in the home directory.
- Actions are subprocesses of `/usr/local/bin/mlsk` with a fixed argument list, not code inside the bot. The time of the pause in the backup confirmation is estimated from the last record (`stopped_s`).
- T6 and T7 (messages for an unreachable Telegram, a failing outage logged once) were already covered by the existing code; the bot adds the 429 `retry_after` and a pause that grows up to 60 seconds.
- The menu is registered again on `bot enable` and when the actions flag changes; `bot disable` clears it.
- Open facts for the test on the Pi: the host resolving `api.telegram.org` while Pi-hole is stopped during a backup (the bot must not die); `setMyCommands` and the buttons on a real phone; the WUD self-update notice after a real update; and how WUD 9.7.0 treats the `latest` tag (expected: kind `digest`, WUD pulls and recreates the container, the compose file keeps `repo:latest`, a digest pin is rewritten only when there was one).


## Host checks

No compatibility with earlier installations. Services are Uptime Kuma's job; this branch watches the device itself.

### 10: `mlsk watch`, `mlsk config`, one timer

- **Sixteen checks (33.4, 36.5)** every five minutes: disk and inodes (system disk, and the data disk when it is a different one), CPU temperature, memory, under-voltage and throttling (Raspberry Pi only), failed system services, container restart loops, disk errors in the kernel log, backup age against the schedule, certificate days left, clock sync, "restart needed" (information only), Tailscale, the ntfy publisher token, an open Vaultwarden sign-up window that outlived its end, and SMART (every six hours; an SD card or a disk without SMART is skipped quietly).
- **No flood of messages**: a message is sent when a state gets worse, a critical one that stays is mentioned again after 24 hours, "back to normal" is sent once. Thresholds have a hysteresis (`recover` below `warning`), so a value that hovers around a limit does not talk every five minutes. The first run writes the state down and speaks only when something is wrong. A message that could not be delivered is tried again at the next runs (about an hour) and is never delivered twice.
- **Weekly summary**: one information message, by default Monday 09:30, such as `Uptime 14 d, disk 61%, last backup OK, 2 updates pending, cert 58 days.` plus the open alerts.
- **Straight to the channels**: messages go through `notifications.notify`, not through Uptime Kuma, so alarms work when Kuma does not.
- **Heartbeat**: AutoKuma gets a push monitor (`autokuma/monitors/watch.json`, "Host checks (mlsk watch)"); the timer reports to it after every run. Four missed runs turn the monitor down.
- **State**: `_lab/watch-state.json` with its own format version. The Telegram bot reads the open alerts from it (branch 11).
- **`mlsk watch`** shows the checks now and sends or saves nothing. **`mlsk config show`** and **`mlsk config set KEY VALUE`** (also `default`) change the thresholds, the summary day and time, and the upstream DNS of Pi-hole (`dns.upstream`, read from and written to Pi-hole's own settings; Pi-hole restarts and the old servers come back when it does not start). A value that would break the order of a set (for example `disk.warning` above `disk.critical`) is refused and nothing changes.
- **`mlsk doctor`**: new section HOST CHECKS (when the timer last ran, open alerts, SMART per disk or "SMART not available for this disk"). **`mlsk selftest`**: new area `Host` (the timer ran in the last 20 minutes; nothing is open). The test message to Telegram gets one more try after three seconds and a clear text when it still fails.
- **Rename**: the phase `alerts-timer` is `watch-timer`, the unit `melsankel-alerts` is `melsankel-watch` (`workflow_version` 7); `mlsk internal alerts-check` is `mlsk internal watch-run`. `smartmontools` is installed (its own service stays off).
- Tests: new `dev/tests/test_watch.py` (the settings and their order, every check with warning, critical and recovery values, the rules against a flood, the retry queue, the summary, the state file, the lock, the monitor file, `config`, `doctor`, `selftest`, the timer script); existing tests follow the rename.

### Deviations from the review document (10)

- `doctor` stays read-only: it shows the last run and open alerts from the state file and does not run the checks itself; `mlsk watch` runs them.
- The sign-up warning (check 15) fires only after the window ended and was not closed; an open window inside its time is normal.
- The restart loop (check 7) is one reading for all containers, with the names in the text.
- `dns.upstream` is read from Pi-hole's `.env`, not from the watch settings file, so there is only one truth.
- `vault_signups_expire` (the safety net of the sign-up window) now runs inside the same lock as the checks, because it restarts Vaultwarden. While a backup holds the lock the run prints "Skipped" and ends successfully (R10).
- Open facts for the test on the Pi: `smartctl` on a USB bridge (the SAT mode is tried), the push monitor reaching Uptime Kuma, `vcgencmd` values on the real board.

## Unknown addresses

No compatibility with earlier installations. One area (9a): what Nginx Proxy Manager (NPM) answers when nobody serves the address.

### 9a: a real 404 for every unknown address

- **404 Host for `*.DOMAIN` (24.8, 24.10)**: `proxy_sync` makes (idempotently, before the quiet nginx check) a "404 Host" for the wildcard name with the existing wildcard certificate, Force SSL and HTTP/2. A typo such as `vualt.DOMAIN` answers **HTTP 404 with the melSanKel page** over HTTPS; over HTTP it goes to HTTPS first and then answers the same (N15). Hosts with their own proxy win, because nginx prefers an exact name to a wildcard. The page (24.10: neutral text for the family, no script, no outside resource, no `$`) is written on one line into the advanced text of the 404 Host with `'` escaped, the form that passed on the Pi.
- **Device address and foreign names over HTTP**: the NPM setting `default-site` becomes the built-in `404` (the value `html` would answer 200). It is changed only while it is still the factory page; any other value somebody chose stays.
- **Idempotent and respectful**: a 404 Host for the same name that somebody else made is never touched. A host made by melSanKel carries a mark with the fingerprint of the text it wrote; it is replaced by a newer text only while its text still matches that fingerprint (the owner did not edit it).
- **Never stops an installation (N1)**: every error is a line in `<stacks>/_lab/operations.log` (nothing new in the terminal); `mlsk repair proxy` tries again. A wrong NPM answer cannot leave nginx broken, because NPM tests a new host and removes it when nginx refuses it.
- **`block_exploits` stays off (N10, cancels C11 and N7)** and N9 (no upload limit, 600 s timeouts) stays; both now have a comment in the code that says why. **N11 (documented)**: the certificate is for `*.DOMAIN` only, so `https://DOMAIN` without a subdomain ends in a certificate error. No application uses the bare name.
- **`mlsk doctor`**: new row `Unknown addresses` in ACCESS (OK, or what is missing and `mlsk repair proxy`). It only reads.
- **`mlsk selftest`**: new area `NPM` (38.3): an unknown name over HTTPS answers 404 (with the melSanKel page, or "a page of your own"), the device address over HTTP answers 404, an unknown name over HTTP redirects to HTTPS. `SKIPPED` while no core services are listed.
- **`mlsk proxy-sync` is gone (35.4)**: `mlsk repair proxy` is the command; messages and `mlsk help` follow.
- Tests: new `dev/tests/test_default_site.py` (page rules, the nginx text read the way nginx reads it, the 404 Host once and never over another, update only while unedited, default site only from the factory page, an NPM error never stops `proxy_sync`, `doctor` row, the `selftest` checks and `plain_get`); `test_text_rewrite.py` and `test_output_helpers.py` know the new NPM paths.

### Deviations from the review document (9)

- The page is a constant in `src/default_site.py`, not `assets/default-site.html`: the installed `mlsk` is a copy of `src/*.py` (and three JSON files), so a separate file would not arrive. The text and look are those of 24.10. (24.8a, the page as an external file, was rejected by the owner and is not built.)
- N1 says the next `mlsk repair proxy` **or `doctor`** tries again. `doctor` stays read-only like the rest of it: it shows the problem and names `mlsk repair proxy`, which repairs it.
- Open facts for the test on the Pi (no nginx or NPM in the build environment; the nginx text was checked only with a reader that follows nginx's quoting rules): `nginx -t` inside NPM accepts the text (test document step 9.8); the 404 Host mark (`meta`) is kept by NPM; the answer for the device address over HTTP.

## Removal

No compatibility with earlier installations: `uninstall --full` is gone and `bash install.sh uninstall` is the only removal. The branch is built in areas 8a to 8c.

### 8a: one removal, confirmed with the host name

- **One command (13)**: `bash install.sh uninstall` (also `mlsk uninstall`) removes everything the installation made; `--full` is gone and reported as an unknown option. `--dry-run` previews. `--json` stays for the full plan but is hidden from help (35.4). The separate "keep application data" path and `keep_mount_config` are removed: data, the Bitwarden CLI with its data, the fstab entry and the mount always go.
- **Confirmation (17.1)**: after the preview the owner types the **host name** shown in it; Enter or any other text cancels with no change. There is no removal without a terminal. A Pi-hole in the removal adds the question "I have already changed the DNS of my router" (U11); Docker objects that melSanKel did not create (containers, images, volumes created after the installation) add a question of their own, only when melSanKel installed Docker, because they are deleted with it (U1).
- **Preview (13.2)**: host name, services and their data, Docker volumes removed with them, folders, host files restored, whether Docker goes, the number of foreign containers, images and volumes, where the local backups stay (`~/melSanKel_backups` by default, never touched), which remote backups stay (Google Drive, Samba, with their location) and the Pi-hole warning. A local backup folder inside a folder that is removed stops the removal before the question.
- **What Docker holds** (`src/uninstall_docker.py`): our container carries our label and belongs to our Compose project; an image is ours when its repository is in our Compose files (older versions after an update stay ours, as do untagged leftovers); a volume is ours when it belongs to our Compose project.
- **Leftovers**: the container `wud-self-update`, which WUD leaves after it updated itself, is removed when it comes from our WUD image; the temporary timer `melsankel-vault-signups-close` is stopped and its failed state cleared; `bw logout` runs before the Bitwarden data is deleted (U6).
- **Manual steps from the journal (U10, U12)**: the last report replaces "Check package dependencies ..." with a numbered list: Tailscale Admin (device, the `/32` route, Split DNS), the router (DNS and DHCP reservation), Google access or the Samba folder where the remote backups stay, ntfy and Tailscale on the phones, DNS caches and the DuckDNS domain, and the SSH login because of the `docker` group. Only what applies is listed. The exit code is 0 when everything was removed, 1 when something needs a look (2 stays for a wrong command line).
- **Help**: `bash install.sh help` has one `uninstall` row ("Remove melSanKel and everything it installed") and the `--json` row is gone; `mlsk help` lists `mlsk uninstall` as well as the preview.
- Tests: new `dev/tests/test_uninstall_confirm.py` (no `--full`, the host name, the questions, a cancelled run changes nothing, the removal order, the manual steps, Docker counts and the helper container); `test_uninstall.py`, `test_uninstall_integration.py` and `test_rollback_host.py` follow the single command.

### 8b: what the installation changed on the host is taken back exactly

- **Packages (U2, R16)**: every `apt install` of the installation (the setup tools, step 2, Tailscale, Node.js, `e2fsprogs`) writes the state before and after into the journal (`apt-before`, `apt-after`). The first call keeps the state before any package was touched. The removal purges the packages melSanKel installed **plus exactly the packages those runs pulled in**, after `apt-get update` on the restored sources and a simulated `apt-get -s purge`: if apt would remove anything else, only the packages melSanKel installed itself are purged, and if even that is not safe nothing is purged and the item goes to manual review. No `autoremove`. A package that was on the server before and only got the "manually installed" mark from an install gets `apt-mark auto` again.
- **Docker data (U1, U3)**: after the purge of Docker (only when melSanKel installed it) `/var/lib/docker`, `/var/lib/containerd` and now `/etc/docker` are deleted and `docker0` is removed. Foreign containers keep Docker in place unless the owner agreed in the preview (8a).
- **Tailscale (U4)**: the two settings melSanKel changes (`--accept-dns`, `--advertise-routes`) are written to the journal before the login and before `tailscale set` (first record counts, nothing else of the prefs is kept). The removal signs a Tailscale installed by melSanKel out before it is purged, and sets the two values back when Tailscale was already there. A session that may run through Tailscale is never cut: the logout then goes to manual review.
- **Folders (U8, U14)**: `journal dir-before` records whether `/root/.npm`, `/etc/docker`, `/etc/containerd` and the two `*.service.d` folders exist before the step that may create them. The removal deletes only what did not exist before: the npm cache with its content, the others only when empty.
- **Group (U13)**: the `docker` group is deleted once it is empty, after the user left it (this was already in place; now covered by a test).
- Tests: new `dev/tests/test_uninstall_host.py` (apt additions and marks, the plan check and its fallbacks, Tailscale both ways, created folders, foreign Docker with and without consent).

### 8c: reset, the snapshot tool, help

- **`reset` removes the whole `~/.config/melsankel` (U5)**: after every entry was checked (no symbolic links, nothing owned by another user) the folder goes as a whole, so a new file such as `bootstrap-packages.json` is never forgotten. `~/.config` goes too when the installation created it (the setup notes that in `.created-config-parent`, `src/config_home.py`) and nothing else lives there.
- **The clone is cleaned (U7)**: besides `install-details.log`, `install-events.jsonl` and the reports, `src/__pycache__` and `dev/tests/__pycache__` (left by Python through sudo) are deleted; an old `install-debug.log` (from the removed `record` command, with the recovery key in plain text) is deleted with a warning. The clone itself stays.
- **`reset` checks the host first (13.1)**: it refuses while Docker data (`/var/lib/docker`, `/var/lib/containerd`, `/etc/docker`), the bridge `docker0` (a restart removes it), the empty `docker` group, a folder the installation created (`/root/.npm`, ...) or the Bitwarden CLI data is still there (U1, U3, U6, U8, U13). Docker that was on the server before is not checked.
- **`bash install.sh snapshot` and `snapshot diff` (12.5, developer tools)**: the first saves the state of the server before the installation (packages and their "manual" marks, links, firewall rules, listening ports, unit files, files in `/etc`, `/var/lib`, `/usr/local`, `/root` and `~/.config` with size and time, the groups of the user, the two Tailscale settings), the second compares the server with it after `uninstall` and `reset`. The goal is an empty difference; the named exceptions (the clone, `~/melSanKel_backups`) and the paths that change on their own are listed in the output, never hidden. The snapshot is a local file (`.snapshots/`, not committed, mode 600) with names, sizes and times, no file contents and no secrets.
- **Help (35.5)**: `bash install.sh help --dev` shows `test`, `snapshot` and `snapshot diff`; the normal help no longer lists `test` and says so at the end. `mlsk selftest` has the new area `Removal`: it checks that the journal holds what the removal needs (the package state before the first install, the Tailscale settings, the npm cache record) and is `SKIPPED` without sudo.
- **Fixes found while testing**: the removal plan counted a package or group change twice (planned and applied); the restore test of the backup branch wrote the timer units and the journal of the computer it ran on.
- Tests: new `dev/tests/test_reset_cleanup.py` and `dev/tests/test_snapshot.py`; `test_prepare_storage.py`, `test_remove_catalogue.py` and `test_change_journal.py` follow.

### Deviations from the review document (8)

- U9 is not done: the local backups are never moved or deleted (43.1); a backup folder inside a folder that is removed stops the removal instead.
- The foreign Docker objects are counted by repository, not by creation time: an image counts as ours when its repository is in our Compose files (older versions after an update, untagged leftovers), so an update by WUD does not ask a question.
- The packages pulled in by `apt` are taken from the state before and after each install run (U2) and are purged only together with the packages melSanKel installed when apt's simulation shows nothing else would go; otherwise only our own packages are purged. A package that is still needed by something else is left in place and reported, never forced.
- `reset` also waits for the restart when `docker0` is still there (U3), so the verification is complete before the journal is erased.
- The exit code after a removal is 0 for `COMPLETE` and 1 when something needs a look; 2 stays for a wrong command line (35.1 point 7).
- `bash install.sh pin-images` stays in the normal help under `MAINTENANCE`; the review's help (35.2) has no row for it.
- The snapshot is stored in the clone (`.snapshots/`), not under `/var/lib/melsankel`, because `reset` erases that folder.
- Open facts for the test: the field names `AdvertiseRoutes` and `CorpDNS` of `tailscale debug prefs`; whether `purge` removes `/var/lib/tailscale` (the removal does not delete it itself); whether `tailscale logout` works as expected right before `purge`.

## Operating systems and architectures

No compatibility with earlier installations: the format of `config.toml` is now version 3 (an older file is refused with the usual message; removal still reads it). The branch is built in areas 7a to 7d.

### 7a: supported systems, package sources, signing keys

- **One list of supported systems** (R13, 10.3, 11.3): `src/supported_systems.json` names Debian 13 (`trixie`) and Ubuntu 26.04 LTS (`resolute`) on ARM64 and AMD64; a new release is added there and nowhere else. `src/os_support.py` reads `/etc/os-release` and classifies the system: `supported`, `derivative` (Raspberry Pi OS, Armbian, Linux Mint and others whose base `ID_LIKE` plus codename is a listed release), `untested` (another Debian or Ubuntu release, for example Debian 12 or Ubuntu 24.04) and `unsupported` (any other family, no known release name, or a processor/userland that is not ARM64/AMD64).
- **Untested releases ask once**: the setup warns that the system is not on the list and needs `[1] I understand, continue on this system`; the choice is saved as `system.os_support`. Everything else stops **before any change** and says what was found and what is supported (T28).
- **The architecture of the installed system, not of the kernel** (10.3): `dpkg --print-architecture` must agree with `uname -m`. A 64-bit kernel with a 32-bit Raspberry Pi OS (`aarch64` and `armhf`) is refused with an explanation.
- **Docker and Tailscale repositories follow the system**: `system.os_family` (`debian` or `ubuntu`) and `system.os_codename` are saved in `config.toml` (readable by the scripts, `verify` compares the codename too). `system.sh` and `tailscale.sh` build the URLs from them instead of `debian/trixie`. The step-1 preflight, the setup, step 2 and `mlsk selftest` (area `System`) all use the same module.
- **Signing keys are pinned** (R5): `src/apt_keys.json` holds the fingerprints of the Docker, Tailscale and NodeSource keys. Each key is downloaded into a temporary file and checked before anything is installed; a key with another fingerprint is refused with the expected value shown. The fingerprints of Tailscale and NodeSource were checked against the long key ids that apt reports as `NO_PUBKEY` (`458CA832957F5868`, `2F59B5F99B1BE0B4`); they are listed as an open fact in the test document until they were seen on a real server.
- **No `/root/.gnupg`** (R15): keys are read in a temporary key ring (`gpg --homedir`), also when NodeSource's key is converted.
- Neutral wording: "Debian 13" and "Raspberry Pi" no longer appear in the messages of the scripts.
- Tests: new `dev/tests/test_os_support.py`; `test_host_checks.py`, `test_text_rewrite.py`, `test_setup_config.py`, `test_flow_restructure.py` and the shell fixtures follow.

### 7b: verified or latest versions of the services

- **One question in the setup** (section SERVICE VERSIONS, after the notification choice): `[1] Verified versions (recommended)` or `[2] Latest versions`; saved as `images.mode` in `config.toml`; it can be changed with `bash install.sh settings` only until the first change of the server. After the installation there is no command to change it; services are updated with the button in What's Up Docker. `FORMAT_VERSION` is 3.
- **Verified** is what branch 5 built: `repository:tag@sha256:...` from `src/image_audit.json`.
- **Latest**: Compose gets `repository:latest` without a digest; step 2 pulls the latest images (a local copy is not enough because the tag moves). `mlsk selftest` area `Images` is `SKIPPED` with the reason; `mlsk doctor` shows `Image digests: not used in latest mode`; `sudo mlsk repair files` only repairs owner and mode and never writes a digest. The Mailpit webhook still depends on the pinned ntfy version (the newest ntfy is never older than the pinned one), so no version is guessed. **The Bitwarden CLI stays pinned** (2026.10.1).
- **What WUD 9.7.0 does with `latest`** (read from the source, `Docker.ts`): the tag is not a semantic version, so WUD proposes no other tag and compares only the digest (`wud.watch.digest=true` is on every container); the update kind is `digest`. The version filter of WUD itself (`wud.tag.include`) is therefore left out in latest mode. Left as an open fact for the test: what the `dockercompose` trigger does on a digest update of an unpinned `latest` image.
- Tests: new `dev/tests/test_image_mode.py` (both modes in Compose, WUD labels, the list of step 2, the setting, the old format, selftest, repair).

### 7c: renamed commands

- **`bash install.sh refresh-cli`** replaces `update-cli` (it also copies `supported_systems.json` and `apt_keys.json` to the folder `mlsk` runs from).
- **`mlsk internal NAME`** for the commands the installation runs itself: `bootstrap-dns`, `bootstrap-core`, `duckdns-cert`, `ntfy-init`, `wud-setup`, `backup-recover`, `autokuma-status`, `beszel-setup`. The old names are gone; the scripts, the phases and every message that tells you what to run use the new form. They are not in `mlsk help`.
- Tests: new `dev/tests/test_internal_commands.py` (the old names are refused, nothing calls them in the old way, hidden from help).

### 7d: CI

- GitHub Actions runs the offline tests on `ubuntu-24.04` and `ubuntu-24.04-arm` (both architectures) and, not required, in clean `debian:13` and `ubuntu:26.04` containers (`supported-systems`, `continue-on-error`).

### Deviations from the review document (7)

- The list of supported systems is exactly Debian 13 and Ubuntu 26.04 LTS (10.3, 11.3); older releases ask for a confirmation instead of being blocked.
- Image mode, `refresh-cli` and `mlsk internal NAME` are owner decisions of 4 November 2026 (not in the review document).
- The container jobs of the CI are advisory: a container has no init system, and the real check of a system is the installation on a real computer.

## Backup

No compatibility with earlier installations: an old `backup-settings.json` (version 1 or 2) is refused with a message, and the commands `backup-all`, `restore-test` and the restore during installation are gone. The branch is built in areas 6a to 6f.

### 6a: settings and destinations

- **Backup settings version 3** (`backup_settings.py`, 40.2, 43.1): any subset of the destinations `local` (a folder on this device or a mounted disk), `gdrive` and `samba`, including none. `revision` changes only when a destination or the local folder changes (R1); the list `tested` says which destination passed its round-trip test. Retention (default local 7, remote 30), limits in bytes (0 means none) and the schedule (`day`, `week` or `custom`, minimum interval 23 h) are validated in one place.
- **Local folder** (10.2): a full path starting with `/`; a folder inside the data folder is allowed; protected system folders and the clone of the repository are refused; the mount identity is saved so a disk that is not mounted is never mistaken for the folder.
- **Google Drive** (own client id is optional) and **Samba** (`//host/share/path`, the DNS note) are checked with the real round trip: an encrypted test file is uploaded, downloaded and decrypted with the recovery key.
- **Recovery key typed once per run** (`backup_configure.Key`, 10.2 step 9): the key is created only after the destinations are chosen (destinations first, then the key); with no destination there is no key and the phases `first-backup` and `backup-timer` are skipped.
- Tests: new `dev/tests/test_backup_settings.py`, `dev/tests/test_backup_configure.py`; `dev/tests/test_backup_targets.py` follows version 3 (real rclone and age when installed: round trips, quota refusal, retention, the key-less check, removing a destination).

### 6b: one backup run

- **Order of a run** (40.2, `backup_run.py`): preflight (no service is stopped when it fails; critical notice) → copies that did not reach a destination earlier → notice `Backup starting` through every channel and a 10 s wait → Uptime Kuma maintenance window → services stop (AutoKuma first) → archive → services start → window ends → local retention, uploads, remote retention → report → push to the Uptime Kuma push monitor when at least one destination is verified.
- **Staging**: without a local destination the archive is made in `<stacks>/_lab/staging` and deleted when every destination has it; copies that failed are kept in `_lab/backup-pending.json` and tried again at the next run (40.2 point 8).
- **Report**: critical when no copy exists, warning for a partial one, `recovery` after an earlier failure, otherwise `info` ("Backup finished"). The result (`backup-result.json`) holds targets, errors, archive, size, duration, stopped time, restart failures and the last success per destination. The stopped time of the last run is the estimate in the next notice (T3).
- `mlsk backup now` replaces `backup-all`. `sudo mlsk backup-recover` stays for an interrupted run (`backup-resume.json`).
- Tests: new `dev/tests/test_backup_run.py` (order, failures, partial copies, restart failure, resume).

### 6c: restore and key change

- **`sudo mlsk backup restore [FILE]`** (40.5 to 40.7, `backup_restore.py`) replaces the restore during installation (`restore_install.py` is removed). The archive is checked (checksum) and decrypted into `_lab/staging/restore-<time>` first (three attempts at the key), the device is compared with the manifest (system, domain, user, user id and LAN IP must match; the architecture may differ), you type `RESTORE`, the services stop, the existing folders are moved to `_lab/restore-previous-<time>`, the data is copied with owner, mode and time, the services start and must be healthy. If they are not, the previous data goes back by itself. Tailscale is not part of an archive. Afterwards the backup timer and the monitor are set up again.
- **`sudo mlsk backup rotate-key`** (40.5 b, 43.2 point 6): every destination must be reachable, you type `ROTATE`, the new key is shown and typed back once, a new backup is made with the new public key (kept), decrypted as a check, and only then are all other copies deleted and the new public key saved.
- `sudo mlsk backup test [--source ...]` decrypts the newest copy of a destination into a separate folder and checks it.
- Tests: new `dev/tests/test_backup_restore.py` (real age; mismatch of host facts, wrong key three times, rollback, rotation).

### 6d: schedule, timer and Uptime Kuma

- **The timer follows the settings** (`backup_timer.py`): `melsankel-backup.service` and `.timer` are written by `apply()` (root, change journal before and after); `ExecStart=/usr/local/bin/mlsk backup now`; `OnCalendar` comes from the schedule; `Persistent=true`. `sudo mlsk backup timer` applies it again. No destination means no timer.
- **Push monitor and maintenance window** (`kuma_api.py`, 20.1, 40.2): the static AutoKuma monitor `autokuma/monitors/backup.json` (type push, token of 32 letters and digits, `active:false` when there is no destination, interval 1.5 times the schedule). A maintenance window is created before the services stop and removed afterwards through Kuma's own Socket.IO interface (handlers read from the Uptime Kuma source).
- **Phases** (R1): only a new destination or folder invalidates `backup-ready` and `first-backup`.
- Tests: new `dev/tests/test_backup_timer.py`; `dev/tests/test_kuma_api.py` and `dev/tests/test_phase_state.py` follow.

### 6e: summary, selftest, notices

- The final summary lists the chosen destinations with their state and the schedule in words; without a destination it says so and shows `mlsk backup configure`. `mlsk selftest` area `Backup`: one check per destination (last verified backup and its age); no destination is `SKIPPED` (on purpose). The periodic check (`notifications.py`) reports the age per destination.
- `mlsk help` lists `backup now|configure|targets|test|restore|rotate-key`. The directory `<stacks>/_backups` is no longer created. `mlsk uninstall` knows the backup units and files.

### Deviations from the review document (6)

- A normal successful backup is an `info` notice ("Backup finished"); `recovery` only after an earlier failure.
- The push to Uptime Kuma happens only when at least one destination is verified.
- Extra command `sudo mlsk backup timer` (applies the schedule; used after a restore).
- `uid` is part of the host facts of a manifest (the restore compares it).
- `custom` schedules read the interval from `systemd-analyze calendar`; when that is not possible the UTC fallback is used and said so.
- Names: containers `mlsk-*`, network `mlsk_lab` (handoff).

## Core services

No compatibility with earlier installations. The branch is built in areas 5a to 5e; this list grows with each area.

### 5a: pinned images

- **Every core image is pinned and written literally** (section 8, 20.2, 30.5, 30.6): `compose.yaml` carries `repository:tag@sha256:digest`; `.env` no longer holds `IMAGE_*` values. `src/image_audit.json` is the one list (`src/core_images.py`). The generator never writes an `image:` line again after the first build, so a change made by WUD or by you is kept when the services are generated again.
- **`bash install.sh pin-images [--write]`** reads the version tags, digests and platforms of the core images (and the Bitwarden CLI version from npm) from the registries. It only shows the result unless `--write` is given. The pins in the repository were read on 2026-11-03 and are marked `verified: true`; `mlsk selftest` (Images) fails while one is not verified. WUD is pinned to 9.7.0.
- **Step 2 downloads the pinned images** (`scripts/images.sh`, phase `images`) for this platform, so step 7 does not wait for the registry.
- **Bitwarden CLI is pinned** (R5): `src/package_pins.json`; the installed version is exact.
- `mlsk selftest` has the area `Images`: `pinned` (every core image has a digest) and `pins` (read from the registry). The workflow version is 4.
- Tests: new `dev/tests/test_core_images.py` (literal images, a generator that keeps changed lines, the pin tool against a fake registry, the `while read` guard over all scripts, the step 2 phase, the selftest area).

### 5b: ntfy, Uptime Kuma and AutoKuma, Mailpit

- **ntfy has three users and two topics** (20.3, 31, N3, N4, N6): the administrator (by hand only), `publisher` (may only write; melSanKel sends with its access token) and `reader` (may only read; for phones). Topics: `lab-alerts` (what needs attention) and `lab-info` (updates, information). `deny-all` stays; the access rules are explicit. Cache for 7 days and SQLite in WAL mode. `mlsk ntfy-init` creates users, rules and token (safe to repeat; a token that ntfy does not know, for example after a restore, is replaced). The phones get `reader` (Vaultwarden entry `ntfy (phones)`) and the guide names both topics.
- **Messages do not depend on DNS, the proxy or the certificate** (N8): melSanKel sends to the ntfy container over the Docker network, WUD sends to `http://ntfy`, Uptime Kuma too. The public address is only the second try. Levels critical, warning and recovery go to `lab-alerts`, info to `lab-info`. `mlsk ntfy-test` sends one test to each topic.
- **Uptime Kuma account is created automatically** (K4, step 7): `mlsk kuma-setup` makes the account through Kuma's own Socket.IO interface with a random password, saves it in `autokuma/.env` (it reaches Vaultwarden in step 8, entry `Uptime Kuma`), keeps the history for 30 days (K5), sets the time zone (K7) and starts AutoKuma. If an account exists that melSanKel did not create, you are asked for its login (the old manual way). The manual step of step 8 is gone; `scripts/kuma-account.sh` and `mlsk autokuma-connect` are removed.
- **Uptime Kuma alerts** (C3, 20.1): `mlsk kuma-channels` (step 8, after Telegram and WUD) creates the channels the notification choice asks for: ntfy (topic `lab-alerts`, with the publisher token) and Telegram. `mlsk telegram setup` extends them later. A DNS monitor asks Pi-hole for `vault.<domain>`; the monitor of ntfy reads `/v1/health` (N4). Not in this branch: the push monitor and the maintenance window for the backup (branch 6).
- **AutoKuma has no Docker socket** (K1) and the unused `kuma.*` labels are gone (K2); Uptime Kuma asks `<server>` and then `9.9.9.9` for names (K3), so alerts can leave while Pi-hole is down. AutoKuma and two-step login: the final list says not to turn it on for the Uptime Kuma account (C16).
- **Mailpit** (23): messages older than 30 days are deleted (`MP_MAX_AGE`). A new message sends sender and subject (never the text) to `lab-info` through a webhook with an ntfy template. It is switched on only when the pinned ntfy is 2.14 or newer (the pin tool decides the version); with Telegram only there is no notice.
- `mlsk selftest` has `ntfy publisher token` and `Mailpit new mail notice`. `mlsk help` lists `kuma-setup`, `kuma-channels`, `autokuma-login` (manual) and `ntfy-test`. Workflow version 5: step 7 has the phase `kuma-connected`; step 8 has `kuma-channels`.
- Tests: new `dev/tests/test_kuma_api.py` (the real Socket.IO script against a fake Kuma, run with Node) and `dev/tests/test_core_notify.py`; `test_kuma_account.py` is removed.

### 5c: WUD updates the services

- **WUD is the updater** (30.5, 44): the `dockercompose` trigger runs by hand only (`AUTO=false`, no automatic updates anywhere), with rollback on a failed health check, `STRICT_DIGEST` (a pinned digest is never dropped) and self-update with a 180 s wait (`wud-self-update` is the helper that stays behind by design). The folder of the stacks is mounted read-write under the same path; the Docker socket stays read only. WUD itself stays on its own major version (`wud.tag.include`). The generator never rewrites `image:` after the first build (5a), so an update that WUD wrote is kept.
- **Login for the web interface** (W1): the generated settings follow the WUD 9.7.0 documentation (`WUD_AUTH_ADMIN_USER`/`WUD_AUTH_ADMIN_PASSWORD`, plus a random `WUD_AUTH_SESSION_SECRET`). The account is created by the installation and its password goes to Vaultwarden (W5). The first start of the web interface in a private window is a test item.
- **One check a week** (W2): Monday 09:00 instead of every day. Nothing is updated by a check.
- **Notices by kind** (45.2): `Update available: X` for minor and patch (quiet, `lab-info`), `Major update available: X` for major (normal priority, with a warning that it may need migration and the release notes), `Updated: X`, and `Update failed: X` / `Rolled back: X` (`lab-alerts`, priority 4). A change of the digest alone never sends a single notice (it is in the list below). ntfy gets them with the publisher access token (N3) over the Docker network (N8); Telegram gets the same texts. The texts are in `wud/notifications.env` (single quotes, so Compose changes nothing), and the test runs every text as the JavaScript template WUD uses.
- **Release notes and names** (45.2): every core service has `wud.display.name` and a fixed `wud.link.changelog` (its GitHub releases page).
- **`mlsk updates`** (45.2): lists the updates WUD found with the columns App, Current, New and Kind (`major`, `minor`, `patch`, `prerelease`, `digest`, or `tag` when WUD cannot tell). The kind comes from WUD, not from a guess. It reads the WUD API with the saved login and never shows the password.
- `mlsk selftest` has `WUD login and triggers` (the saved login works; the update trigger and the notices of the selected channel run). `mlsk help` lists `mlsk updates`.
- Tests: new `dev/tests/test_core_wud.py`; `test_backup_lifecycle.py` and `test_output_helpers.py` follow the new settings.
- Not in this branch: the clean-up of `wud-self-update` on uninstall (branch 8), the notice of a finished self-update (`mlsk watch`, branch 10, and the bot, branch 11), `/update` in the bot (branch 11).

### 5d: Beszel and Homepage

- **Ten core services**: Beszel (history of this server, `https://beszel.DOMAIN`) and Homepage (the start page, `https://home.DOMAIN`) join the core. Both are pinned like the others (`beszel/app`, `beszel/agent`, `homepage/app` in `image_audit.json`; the versions were read from the registries with `bash install.sh pin-images`).
- **Beszel without a hand-made account** (B2, B3, B5): the hub creates its first user from `USER_EMAIL` and `USER_PASSWORD` in `beszel/.env` (the same login is saved in Vaultwarden, entry Beszel). `mlsk beszel-setup` (a step of the installation, also a retry command) signs in through the hub API, reads the public key of the hub, adds this server once (the Unix socket of the agent) and starts the agent with that key. The agent runs only after that (Compose profile `agent`), talks to the hub through a socket in `beszel/data/socket`, has the Docker socket read-only and publishes no port. A server that was renamed in Beszel is not added again.
- **Homepage keeps your changes** (41): `homepage/config/services.yaml` is written by melSanKel only for entries it has not made before (found by the slug in `.melsankel-generated.json`, not by the name shown). Your entries, comments, edits and removals stay. When the file cannot be read, is not valid YAML, has an unusual shape or already has an entry with the same name, nothing is written; the reason is shown and saved in `_lab/homepage-sync.json`. Entries link to the HTTPS addresses and use a site monitor. `mlsk repair homepage` runs the same update by hand; `mlsk start homepage` runs it too. No Docker socket and no labels are used.
- Files that melSanKel writes inside a folder of the app user (Homepage `config`) belong to that user.
- **Installation**: step 7 has the new phases `beszel-started`, `beszel-connected` and `homepage-started` (workflow version 6). The summary shows `Start page` with the Homepage address.
- `mlsk selftest` has `Beszel hub and agent` and `Homepage entries`. `mlsk help` lists `mlsk repair proxy|dns|homepage`. WUD watches the Beszel and Homepage images like the others.
- Tests: new `dev/tests/test_core_beszel_homepage.py` (a fake Beszel hub; the cases of section 41.4 for Homepage); the tests of the number of core services, the step 7 phases and the removed-catalogue checks follow the new core.
- Not in this branch: Beszel alerts (never created, B4) and a longer history (fixed by Beszel, B7); the 404 for an unknown host (branch 9).

### 5e: Pi-hole, Vaultwarden, service commands

- **Pi-hole** (26.4): the history of queries is kept 30 days (`FTLCONF_database_maxDBdays`, the name is read from the FTL source) instead of 91. Every container asks Pi-hole first and Quad9 (`9.9.9.9`) second, so public names still resolve while Pi-hole is down (K3; local names do not). `mlsk doctor` shows the most blocked domains of the last 24 hours, read from the Pi-hole database (the first suspect when an app cannot connect).
- **Vaultwarden registration window** (11.4, V5): `sudo mlsk vault signups open [MINUTES]` (1 to 240, default 15) allows new accounts, prints how the new person signs up and where the verification mail is, and closes by itself: a one-time systemd timer closes it on time, and the five-minute check closes it when that timer was lost (a restart of the server). `mlsk vault signups close` closes it at once. Invitations from an existing account stay possible. `mlsk selftest` has `Vaultwarden registration` (closed, or open with an end time).
- **Vaultwarden admin page** (C8, 20.4): off at first. `mlsk vault admin enable` makes a random token, lets Vaultwarden itself make the Argon2id hash (`vaultwarden hash`, run in a pseudo terminal because it asks for the password on the terminal), saves only the hash, shows the token once and asks `[1] I saved it` or `[2] I did not save it: turn the admin page off again`. `mlsk vault admin disable` turns it off. Vaultwarden prints one warning line about an empty `ADMIN_TOKEN` while it is off; that is expected.
- **`mlsk vault sync`** replaces `mlsk credentials sync` (35.4). `bw` stays pinned (5a).
- **`mlsk list`** shows the services with their state and address; **`mlsk restart SERVICE`** restarts one service and waits until it is healthy (settings that were changed are applied); **`mlsk logs SERVICE`** also shows the Beszel agent and ends quietly with Ctrl+C. An unknown service names the valid ones.
- **`mlsk repair`**: `proxy`, `dns`, `kuma` (the link of AutoKuma), `homepage` and `files`. `sudo mlsk repair files` gives the compose files the owner and mode of the `.env` of the same service (WUD rewrites them as root, 5c.12).
- **`mlsk doctor`** checks Tailscale (state, and the key expiry that would cut the server off, C14), the ntfy publisher token (N10), shows the address of the Nginx Proxy Manager admin page with the SSH way in (N14), warns about open registration and wrong file owners, and lists blocked domains.
- The summary has `Vaultwarden: add a family member, or turn on the admin page` in the optional list. The periodic check (`alerts-check`) closes an expired registration window; the later `mlsk watch` (branch 10) must keep doing that.
- Tests: new `dev/tests/test_core_basics.py` (a program that asks for the password on a terminal, the window, the admin page, list/restart/logs, repair, doctor, selftest, help); the tests of the removed `credentials` command and the checklist follow.
- Not in this branch: `backup restore` and the backup settings (branch 6), `mlsk watch` and SMART (branch 10), the 404 for an unknown host (branch 9), the Telegram bot (branch 11).

### Fixes found on the Raspberry Pi installations

- **Final summary:** the NEXT list now also shows `bash install.sh phones` (set up ntfy on phones) whenever ntfy is a notification channel.
- **Step 2:** the configuration field `system.architecture` is readable by the scripts (it was rejected as unknown and stopped the image download). A test checks that every field a script reads is on the allowed list.
- **Static address on Raspberry Pi OS (Debian 13):** the `90-NM-*.yaml` files that NetworkManager writes into `/etc/netplan` no longer hide NetworkManager. Before, the setup offered only "reserve the address in the router" on that system. Netplan files of the owner still decide as before.
- **Uptime Kuma 2 first start:** without a database type it shows a database wizard and runs no Socket.IO, so the account step failed with `Uptime Kuma cannot be reached`. The service now gets `UPTIME_KUMA_DB_TYPE=sqlite`.
- **WUD notices once:** WUD 9.7.0 sends a rollback notice from every notifier trigger, whatever its `EVENTS` are, so four triggers per channel gave several copies (found on the first Pi test). Telegram now has one trigger (`telegram.mel`, all four events) and ntfy two (`ntfy.mel` for `lab-info`: available and updated; `ntfy.melfail` for `lab-alerts`: failure and rollback). A major update is one notice with a louder text (`MELMAJOR`, `MELOK` are gone; an older `notifications.env` is cleaned); the threshold is `all`, because WUD's `minor` would stop the major ones.
- **Names:** containers and Compose projects start with `mlsk-` (for example `mlsk-ntfy`) and the Docker network is `mlsk_lab`, instead of `rpi-` and `rpi_lab`: melSanKel is not only for the Raspberry Pi. Installations made with the old names are not migrated; do a new installation. A test guards against `rpi-` names in the program.
- **WUD and the digest:** after a WUD update the image line in `compose.yaml` had the new tag but no digest, so `mlsk selftest` (`Images pinned`) failed. `sudo mlsk repair files` now also writes the digest Docker recorded when it pulled the image back into the line, and `mlsk doctor` shows `Image digests` with the same fix.
- **Pins:** the image and `bw` pins in the repository were read from the registries on 2026-11-03 (`verified: true`).

## Installation flow

No compatibility with earlier installations: a configuration of another format version is refused, and the answer is to remove the installation and install again.

- **Ten numbered steps** (section 8, R11, T21): `Step N/10: Name` is shown in the installation and in `bash install.sh status` (`DONE`, `IN PROGRESS`, `STALE`, `PENDING`, `Steps: N of 10 done`). The internal step names stay in the log only; an unfinished step is named for the owner (`Step 4, "Start DNS and the proxy", is not finished yet`). The order: 1 check this server, 2 install the system (Docker, Tailscale package, Bitwarden CLI), 3 connect Tailscale, 4 start DNS and the proxy, 5 network access (stable address, Split DNS), 6 HTTPS certificate, 7 core services, 8 accounts (Vaultwarden, Uptime Kuma, Telegram, WUD, Vaultwarden connection), 9 backups and timers, 10 finish.
- **A clean server only** (section 16, G1, 17.2, 17.4): step 1 stops, with nothing changed, when another container runtime or container data exists, when one of the ports 53, 80, 443, 8080 or 3001 is in use (the process is named), or when the server has less than 1 GiB of memory; it warns below 2 GiB, for an SD card as the system disk and for a disk smaller than 64 GB (repeated where you confirm the data folder). Advice for Raspberry Pi memory accounting is advice only.
- **Stable server address** (section 11.1): the wizard asks `How should the server keep its address?`: reserve it in your router, or let melSanKel set a static address (netplan, NetworkManager or systemd-networkd; otherwise only the reservation). The static address is one journaled file. A rollback timer (120 seconds) is armed first and cancelled only after the address, route and gateway ping work; on failure the file is removed, the previous setup is applied again and the journal records the rollback (`file_rolled_back`).
- **Wizard without the backup restore and without an e-mail question** (R3, section 40.7 d, section 48): the restore choices are gone from the wizard. The address for Let's Encrypt is `USER@DOMAIN` (fallback `admin@DOMAIN`), also the Nginx Proxy Manager login, and the output says it is not a mailbox. If Let's Encrypt rejects it, you are asked for a real address (used only for that registration, not saved). **`backup restore` returns in a later branch (6); until then a new installation cannot restore a backup.**
- **Settings can be changed before the first change of the server** (R9): after the summary `[1] Start installation`, `[2] Change settings`, `[3] Pause installation`; `bash install.sh settings` does the same later (domain, server address, notifications, all questions again). A numeric choice has no default; Enter only asks again (49). The summary uses the menu labels (T15), the menu lines explain each option (T16, N2) and the checklist of what to have ready follows the choices (T14). One sentence warns that the domain is tied to the Vaultwarden address (V7).
- **One reboot block** after the external disk is prepared (T17); one reconnect notice before step 3; the sudo password is announced when the administrator access expired (R8).
- **Accounts** (C9, V6, R6, K6, section 8): Vaultwarden registration is closed automatically after you create your account (`mlsk vault signups close`; `INVITATIONS_ALLOWED` stays); the final list explains the e-mail check through Mailpit, two-step login and the Uptime Kuma status page; Split DNS and the devices are explained once (I11, 25.3, `scripts/access.sh`); `Disable key expiry` is part of the route step (C14, T1); the DNS check on your computer is not repeated (T2). `bash install.sh guide` is gone; the Uptime Kuma account step is `scripts/kuma-account.sh` (still manual until a later branch).
- **Telegram and ntfy** (N2, T1): Telegram is an account of step 8 when it is selected. When you add Telegram later (`mlsk telegram setup`), the channel becomes `both` without invalidating the finished steps. The final list shows Telegram only for the ntfy channel.
- **Result** (C13): NETWORK shows the server address and how it is kept, the Pi-hole upstream DNS and what a device needs without Tailscale; OPTIONAL: WHAT IS LEFT replaces the phone-guide step.
- Quieter and safer: `mlsk start` is quiet while the core services are being installed (I7); the list of services in `generate.sh` can no longer hide a failing command (R7); a certificate retry asks for a new address only when another attempt follows.
- Configuration format version 2 (18.2): `[meta] format_version`; `install.sh uninstall`, `reset`, `report` and `selftest` still read an older file to remove or diagnose it.
- `mlsk selftest` has new checks `Configuration` (format version) and `Network` (the saved address is the server's address). `mlsk help` lists `mlsk vault signups close`; `bash install.sh help` lists `settings` and no longer `guide`.
- **Not in this branch**: `mlsk vault signups open` (5e), the `mlsk watch` timer, the answer to an unknown host name (404), the backup restore (6), image pre-pull (5a), the automatic Uptime Kuma account (5b).
- Tests: new `dev/tests/test_flow_restructure.py`, `dev/tests/test_host_checks.py`, `dev/tests/test_static_ip.py`; `test_guide.py` became `test_kuma_account.py`; the others follow the new flow.

## Neutral messages

Text only: no new command, no new installed item, no change of behaviour except where named below. no compatibility with earlier installations (English texts only).

- One vocabulary (T27): an installation **step** (not stage or phase), a **service** (not stack, application, Docker project or Compose project) and **melSanKel** (not RPi Lab). `bash install.sh status` prints `Steps: N done, N pending, N skipped`; `mlsk validate` prints `Valid service configurations: N`; the uninstall preview says `Services: N`. Internal names stay (`/opt/stacks`, the `rpi_lab` network, `rpi-<slug>` containers, `RPI_LAB_ROOT`, step IDs).
- No hard-coded "Raspberry Pi" in messages (T18, T28): the backup key, the sudo password prompt, the Vaultwarden DNS message, the local DNS line, the administrator session and the unsupported-system message say "server" or name what was found (`This server runs <system>. melSanKel supports Debian 13 on ARM64 and AMD64. Nothing was changed.`).
- Package steps say what they do (T4, I5): `Already installed: ...` and `Installing: ...` come from the real package state; the step is called `Installing system packages`, `Installing Docker packages`, `Installing Tailscale`, `Installing Node.js prerequisites`, `Installing Node.js` or `Installing npm` (or `Checking ...` when nothing is new).
- Errors say what was found, that nothing was changed, and what to do (T26): Docker (daemon, Compose plugin, existing container data, foreign package source, conflicting packages, unexpected signing key), Tailscale routes and settings, Node.js and the Bitwarden CLI. New shared helpers `die_with`, `join_list` and `package_summary` in `scripts/terminal.sh`.
- Administrator access (T6): one sentence per instruction; commands are labelled with where to run them ("To open an administrator session, run on this server:"); "reconnect" says when (`before you resume`). The Resume block still comes only from `continue.sh`.
- Certificate (I4, T7): one explanation instead of two (in `mlsk duckdns-cert`), the token source (`https://www.duckdns.org`), what happens next, a progress line with elapsed time for the wait of up to 11 minutes, and the SSH tunnel to the NPM web page only after a failed request. `Let's Encrypt` is spelled correctly everywhere.
- `generate.sh` has a heading (`PREPARING THE CORE SERVICES`) and one result line (I6); the Tailscale route step checks `https://vault.<domain>` like all other steps (I14); phones: `iPhone` and `Android` instead of the internal names, grammar fixed, the ntfy app steps name where to enter the server and topic (T12).
- INSTALLATION NEEDS ATTENTION names the condition that is not met (stopped services, services that did not restart after the backup, unverified backup destinations, inactive scheduled checks) with a command for each (I10).
- Decision I15: the nginx check inside Nginx Proxy Manager is silent (its output appears only inside an error), and the proxy count is printed only by the explicit `mlsk proxy-sync` and `mlsk repair proxy`, not after every `mlsk start`/`stop`.
- Five observations of the branch 2 test, done here at the owner's request: a blank line before the confirmation question (after `Configuration saved.`) and before `Installation paused.`; the DNS check on your computer uses `Resolve-DnsName vault.<domain>` (Windows PowerShell), `nslookup vault.<domain>` (macOS, Linux) and `nslookup vault.<domain> 100.100.100.100` (Tailscale Split DNS); the `mlsk help` block `APPLICATIONS` is now `START AND STOP` (`mlsk start|stop|logs SERVICE`); the Vaultwarden e-mail step says where the Mailpit login is (entry "Mailpit", folder "melSanKel") and that the confirmation can be skipped when the account is already verified; `bash install.sh continue` no longer prints `Pi-hole DNS and NPM started. Certificate setup:` with a `continue` command in the middle of the step, only `Pi-hole and Nginx Proxy Manager are running`.
- Already done by branch 2 and therefore not repeated here: I8 (Beszel/Dozzle remark of the Uptime Kuma step).
- `mlsk help` and `bash install.sh help` were only reworded (no command added or removed); `mlsk selftest` and the change journal are unchanged; nothing new is installed or registered.
- Tests: new `dev/tests/test_text_rewrite.py` (banned words in messages, the message helpers, reasons for attention, quiet nginx check, one certificate explanation, unsupported system). `bash install.sh test` runs 33 scripts.

## Core services only

- Removed the 59-application catalogue and everything that served it. Only the eight core services (Pi-hole, Nginx Proxy Manager, Mailpit, Vaultwarden, Uptime Kuma, AutoKuma, ntfy, WUD) are defined and generated; Beszel and Homepage go with the catalogue and return as core services in later branches. No compatibility with earlier installations or backups: a backup that contains an application this release no longer has is refused.
- Removed `bash install.sh full` and `bash install.sh dashboards` (both are now unknown commands), the `full-config` and `dashboards` installation stages, the dashboard code (`set-dashboard`, Homepage `services.yaml` generation, `homarr.*` labels) and the DASHBOARDS and APPLICATIONS blocks of the final summary. The wizard no longer asks about the installation mode (core only or prepare all applications) or a dashboard, and the settings `installation.mode` and `dashboard.choice` are gone. The restore message now reads `Restoring the core services and notification settings from the selected full backup.`
- Removed `mlsk init`, `keep`, `manual`, `autostart`, `monitor`, `credentials add`, `beszel-setup`, `zigbee-prepare` and `clean full`. `mlsk start`, `stop`, `logs`, `list` and `credentials sync` stay for the core services because the installation still calls them. `mlsk list` shows only core services.
- The empty `_media` and `_downloads` folders and the Homepage folder are no longer created or registered in the change journal.
- Fewer confusing messages: the unfinished "Full catalogue prepared. Additional images download on" sentence, the `mlsk keep` output during dashboard setup and the Beszel/Dozzle remark of the Uptime Kuma step are gone.
- `mlsk selftest` has a new `Services` check: only core services may be listed or run as melSanKel containers.
- Tests: new `dev/tests/test_remove_catalogue.py`; `test_full_catalogue_inventory.py` became `test_core_inventory.py`; the other tests no longer assume 67 applications.
- Fixed after the Pi test: `mlsk selftest` (HTTPS and ntfy health) and ntfy notifications now connect to this device's address and verify the certificate for the application name, instead of using the device's own name lookup, which does not have to go through Pi-hole. New `dev/tests/test_pinned_https.py`.
- Fixed after the Pi test: on systems where cloud-init manages `/etc/hosts` (Raspberry Pi OS, Ubuntu), the block with the local domain names disappeared at the next start, so the device resolved `vault.<domain>` to the public address and `mlsk credentials sync` failed. The block is now also written to the cloud-init hosts template (recorded in the change journal, only when cloud-init manages the file).
- `mlsk selftest --notify` now sends its test message with the recovery level (ntfy priority 3, Telegram with sound) instead of the silent info level, so the phone alerts and delivery is noticed.
- `uninstall` also clears what the purge of Docker packages leaves behind, but only when melSanKel installed those packages and no other container exists: the `docker0` bridge, `/var/lib/docker`, `/var/lib/containerd` (never across a mount point or through a symbolic link) and the `docker` group once the installing user has left it. `uninstall --full` also removes the Bitwarden CLI data of the installing user (`~/.config/melsankel-bitwarden`, the logged-in session of the removed vault), the summary recommends a restart after Docker was removed (network rules stay until then), and timers that melSanKel created no longer stay listed as `not-found failed`. `reset` after a restart no longer refuses because IPv4 forwarding is off again when it was only on because of Docker, and the Tailscale-session refusal shows `cd <installation folder>` before the command.
- `uninstall` no longer starts in a session that runs through Tailscale (the removal would cut the connection and leave the packages behind). It says so, asks to turn Tailscale off on the computer and gives the direct `ssh` command and the removal command. The preview (`--dry-run`) and a console login are not affected.

## Locked installation flow and full backups

- Shared clean-install and same-device restore phases, early backup/key verification, numbered manual checkpoints and safe continuation.
- Full version-2 encrypted backups covering managed persistent data, external binds and Docker volumes; explicit exclusions and exact runtime image digests.
- Complete same-device restore with empty-target/scaffold verification, NPM certificates/proxies, metadata and safe symbolic links, and interruption recovery.
- Configurable local backup filesystem, remote targets, schedule, retention and optional GiB limits. Independent destination results and timer activation only after full first-backup success.
- Shared terminal output: 16 ANSI colours only on a terminal (headings bold with an underline, OK green, warnings bold yellow, errors red, commands/paths/URLs cyan, secondary text dim), `[OK] [!] [X]` fallback for non-UTF-8 locales, unframed commands that are never wrapped and are labelled "Run on the server:" / "Run on your computer:", never two blank lines in a row, a spinner with elapsed time on long steps and one line per step without a terminal. `NO_COLOR` and `--no-color` are removed.
- One look for every question: `Enter: <what> [default: X] (required|optional, hidden)`, numbered menus with the prompt `Choice: ` and no default (Enter only shows the prompt again, 49), and confirmations where `1`, `y` or `yes` continue and `2`, `n` or `no` pause. Rejections say what was checked.
- Install event log `install-events.jsonl` (step IDs, phase, duration, exit code, result) and raw `install-details.log` (no colour codes, no typed input). A failed step shows the last lines and the path of the details log.
- New `bash install.sh report` / `mlsk report [--full] [--redact-identifiers]`: one diagnostic file (mode 0600) with secrets always replaced by `<redacted>`.
- New `mlsk selftest [--notify]`: read-only checks of DNS, certificate, HTTPS, ntfy, backup, Tailscale and (with `--notify`) test messages.
- Notification levels (`critical`, `warning`, `recovery`, `info`) with ntfy priority, tags and click link, and Telegram HTML messages (escaped, limited to 4096 characters, rate-limit aware). One failing channel no longer stops the other.
- Removed `bash install.sh record` and the recovery-key transcript guard: nothing records the terminal any more, so the recovery key can no longer reach a transcript. No compatibility with earlier installations.
- `bash install.sh reset` also removes the event log, the details log and saved reports.

## Unreleased - configuration, deployment integration and rollback

- Introduced local runtime configuration and automatic host detection.
- Added a first-run interactive wizard and safe sudo/Docker group checks.
- Parameterized all 67 Docker Compose application definitions, URL generation and DNS.
- Added root-only write-ahead change journal with original-file snapshots, post-change hashes and ownership tracking for application directories.
- Added a preliminary, conservative uninstall dry run and explicit full data removal flow.
- Began migrating shell installation phases, monitoring, certificate and Tailscale guidance.
- Extended offline regression and GitHub Actions checks for alternative host configurations.
- Preserved the existing Compose catalogue and offline-first operation.

**Not a released installer.** Full system rollback, complete integration and real-device acceptance remain to be verified.

## Historical note

The repository was renamed from its earlier Raspberry Pi Lab working title. Historical commit content may retain original host-specific values and must be reviewed before publication.
