# Prepared answers, test runs and your own applications

A test on a device means 30 to 60 minutes of typing. With prepared answers the same installation runs
the same way every time, and only the steps that need you remain.

```
bash install.sh --check --answers answers.yaml --secrets secrets.yaml   # only checks the files
bash install.sh --plan  --answers answers.yaml --apps apps/             # shows what would change, changes nothing
bash install.sh --answers answers.yaml --secrets secrets.yaml --apps apps/
bash install.sh --save-answers used.yaml                                # typing as usual, the answers are written down
```

The options may stand anywhere on the line, also with `continue`. A relative path is made absolute, so
every step of the installation finds the file.

## answers.yaml

One `key: value` per line, comments with `#`, quoted text, lists as `[a, b]`. The first line of data is
`version: 1`. A file may hold only some of the keys: a question that is not answered is asked in the terminal.
A key that melSanKel does not know is an error (a typing mistake never passes silently), and so is a value
that does not fit the question. The error names the file, the key and what is wrong.

The file is read by a small reader of this YAML subset (anchors, nested values and multi-line text are not
supported), because PyYAML is installed only after the first questions.

```yaml
version: 1
provider: duckdns
domain: mylab.duckdns.org
access: none
stable_ip: router
extras: none
channel: both
images: verified
tls: staging
storage: system
start: yes
```

| Key | Value | Meaning |
|---|---|---|
| `storage` | system, external | Where the data of the services goes: on the disk of the system or on another one |
| `storage_disk` | text | The other disk, which has to be ready: its folder such as /mnt/data, its device or its UUID |
| `interface` | text | Network interface, when it cannot be detected |
| `host_ip` | text | Server IPv4, when it cannot be detected |
| `gateway` | text | Default gateway IPv4, when it cannot be detected |
| `provider` | cloudflare, duckdns, lan | Domain provider |
| `domain` | text | Domain name of the provider |
| `domain_in_use` | no, yes | With your own domain: whether it is used for a website or mail already |
| `access` | cloudflare, tailscale, none | How the services are reached from outside |
| `stable_ip` | router, installer | Who keeps the server address |
| `static_ip` | text | The address melSanKel sets, with `stable_ip: installer` (default: the current one) |
| `extras` | nextcloud, paperless, urbackup, none | Extra services, with commas between them |
| `urbackup_place` | server, or a folder such as /mnt/backup | Where the backups of the computers go. They are only there, they are not part of the backup of the server |
| `paperless_languages` | such as Slovenian | Language of most of your documents in Paperless, a name or a code. More are possible, but then letters such as č or ß can get lost in scans. All of them: https://tesseract-ocr.github.io/tessdoc/Data-Files-in-different-versions.html |
| `channel` | ntfy, telegram, both | Notification channel |
| `images` | verified, latest | Which image versions |
| `start` | yes, no | Start the installation after the settings (no = pause) |
| `accept_low_space` | yes | Continue when free space is below the recommended size |
| `tls` | production, staging | Let's Encrypt: production or staging (test certificate) |
| `letsencrypt_email` | text | Address for Let's Encrypt when it rejects the default |
| `backup_local_folder` | text | Folder of the local backups; melSanKel makes a folder for this server in it |
| `backup_time` | text | Backup time HH:MM |
| `backup_schedule` | text | systemd calendar expression |
| `samba_share` | text | Samba share //host/share |
| `samba_user` | text | Samba user name; with a Windows domain: DOMAIN\user |
| `backup_retain_<destination>` | number | Copies to keep on a destination (destination: samba) |
| `backup_limit_<destination>` | number | Maximum space of a destination in GiB, 0 means no limit (destination: samba) |

`storage_disk` names one disk that is ready (its folder such as `/mnt/data`, its device or its UUID). `interface`, `host_ip` and `gateway` are asked only when they cannot be detected.

## Disks

melSanKel never formats, partitions or mounts a disk. A disk for the data or for backups is ready when it:

- is formatted as ext4
- is mounted in a folder under `/mnt` or `/media`
- is mounted after every restart (`/etc/fstab`, best with the option `nofail`, so that the server starts without the disk too)

With a disk that is not ready the installation stops and says what is missing.

## secrets.yaml

Tokens and passwords never go into answers.yaml (a secret there is an error). They go into `secrets.yaml`, or
into environment variables named `MLSK_SECRET_<KEY>` (the variable wins).

| Key | Meaning |
|---|---|
| `domain_token` | Token of the domain provider |
| `tunnel_token` | Second Cloudflare token, for the access from outside |
| `telegram_token` | Token of the Telegram bot |
| `samba_password` | Samba password |

`secrets.yaml` must belong to you and no one else may read it (`chmod 600 secrets.yaml`), and it must not be a link.
Otherwise melSanKel refuses it. Secrets are never printed, never written to the logs and never saved by `--save-answers`.

## Test certificate

`tls: staging` asks Let's Encrypt staging for the certificate. It does not use the limit of 5 certificates per
week. Browsers do not trust it, so use it for tests only. The setup summary says so. Nginx Proxy Manager is
started with `LE_STAGING=true`; check on the first device test that the certificate in NPM comes from the staging CA.

## What stays manual

Choosing the services that Cloudflare opens to the internet, signing in to Tailscale and approving the route and the key, your Vaultwarden and Uptime Kuma accounts, Telegram
`/start`, the display of the recovery key, and the confirmations of the type "did you
approve the route". They need you or a device of yours, so they are never answered by a file. The installation
needs an interactive SSH terminal for them.

## Your own applications: `--apps DIR` and `mlsk app apply DIR`

Every sub-folder of DIR is one application: `compose.yaml`, its `.env` and other files, and an optional
`melsankel.yaml`:

```yaml
name: Paperless            # default: the folder name
slug: paperless            # default: the folder name
service: web               # the Compose service with the web page (together with port)
port: 8000
subdomain: docs            # default: the slug
group: Documents           # its group on Homepage, default: Applications
icon: paperless-ngx        # its icon there, a name from dashboardicons.com, default: a plain one
description: Documents     # the line below its name there, default: none
order: 10                  # smaller first, default 100, then by name
accept_findings:           # findings of the dependency check that you accept
  - "web: uses volumes"
integrations:
  wud: false
backup:                    # what goes into the full backup (default: everything)
  include: true            # false: the app is not in the backup and is never stopped for it
  exclude:                 # folders of the app that are left out, relative to its folder
    - cache
    - data/thumbnails
```

`exclude` takes plain relative paths: no `..`, no wildcards, no absolute paths, at most 64, and `compose.yaml`, `.env`
and `manifest.json` cannot be left out. An app that left folders out is restored as `prepared` and is not started;
the restore lists the missing folders, and `mlsk app deploy SLUG` starts it once they are back.

After the core services are running, the applications are installed one after the other. The files are copied;
the originals are never changed. A failure of one application does not stop the others, and an application that
is installed already is skipped, so the command can run again.

An application with a setting that melSanKel cannot check (a finding, such as `web: uses volumes`) is started only when the
finding is listed in `accept_findings`. A dangerous setting ends in `(high risk)` (privileged, the Docker socket, `pid: host`,
`ipc: host`, a dangerous `cap_add`, an unconfined `security_opt`); list it exactly like that. The command shows the findings that are
missing: copy them into the list and apply the folder again. The result per application is `OK`, `SKIPPED`, `NOT STARTED` or `FAILED`
with the reason, and the command ends with a code other than 0 when one is not installed.
