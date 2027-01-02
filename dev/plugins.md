# Plugins

melSanKel finds some of its parts as files in a folder. Adding one is one new `.py` file in the
matching folder of `src/`. No other file has to be edited. `bash install.sh refresh-cli` and the
installer copy the folders to the installed `mlsk`.

## How it works

- `src/plugins.py` loads every `*.py` file of a folder (files that start with `_` are helpers, not plugins).
- Each plugin declares its parts as plain names at the top of the module. The loader checks every
  name against the interface of its kind.
- A broken plugin stops the program at the start and says which file and why. It is never skipped.
  Only `mlsk uninstall` and `mlsk clean` run with a broken plugin, so a mistake can always be removed.
- `ORDER` (optional number, default 100) sets the order; equal numbers sort by file name.
- `ID` must be unique inside a kind.
- Tests: `dev/tests/test_contract_<kind>.py` runs the same checks on every plugin of a kind, so a new
  file is tested without writing a test.

## One thing, one file

Shared code never compares the name of a service, a channel, a provider, a destination or a network system
(`if slug == 'ntfy'`). It asks the plugin for a value or a function, and the plugin answers. `dev/tests/test_contract_one_file.py`
refuses a new comparison; the few that are not about a plugin are listed there with the reason.

## Kinds

| Folder | What it is | State |
|---|---|---|
| `src/providers/` | Domain provider: how a domain is checked and how the HTTPS certificate is proven | in use (Cloudflare, DuckDNS, a name only for this network) |
| `src/certificate_ways/` | Where the certificate comes from: step 5 of the installation and the renewal | in use (Let's Encrypt, own authority) |
| `src/access_ways/` | How the services are reached from outside, with `scripts/access-<ID>.sh` for its steps | in use (Cloudflare, Tailscale) |
| `src/services/` | Core service: its Compose project | in use (the core services and the extras) |
| `src/notifiers/` | Notification channel | in use (ntfy, Telegram) |
| `src/network_systems/` | Who configures the network interface, and how the address is fixed there | in use (netplan, NetworkManager, systemd-networkd, ifupdown) |
| `src/backup_targets/` | Backup destination besides the local folder (rclone) | in use (Samba, SFTP) |
| `src/bot_commands/` | Telegram bot command | in use (every `/command` of the bot) |
| `src/cli/` | `mlsk` commands, one file per area | in use (see below) |

## `mlsk` command (`src/cli/<area>.py`)

`src/labctl.py` only starts `cli/main.py`. Every file in `src/cli/` (except `base.py`, `main.py` and
`registry.py`) is an area. It registers its commands with a decorator; the parser, the hidden
`mlsk internal NAME` list and `mlsk help` are built from the registrations.

```python
import cli.registry as registry

def _setup_hello(q):                      # arguments of the command (optional)
    q.add_argument('name')

@registry.command('hello', setup=_setup_hello,
                  rows=[('GET STARTED', 55, 'mlsk hello NAME', 'Say hello')])   # row of `mlsk help`: section, number, usage, text
def _run_hello(a):                        # a = the parsed arguments
    print('Hello ' + a.name)
```

`internal=True` hides the command from the help and runs it as `mlsk internal NAME`. `runtime=False`
A row in the section `'ADVANCED'` keeps the command as `mlsk NAME` and lists it in
`mlsk help advanced`. `mlsk help` alone shows only the commands for every day and the topics, `mlsk help all` shows everything. `mlsk help NAME` explains one command, and the tab completion reads the same registrations.
`runtime=False` skips loading the saved settings first (for diagnostics that must work on a half-installed system).
`cli/base.py` holds the shared state (`ROOT`, `HOST`, `DOMAIN`, `run`, `compose`, ...). Code of another
area is reached with `import cli.<area> as <area>` and used as `<area>.name` (so a test can patch it in one place).
`dev/tests/test_contract_commands.py` checks every registration.

## Core service (`src/services/<name>.py`)

One file is the whole Compose project of a service. The catalogue calls `build(shared)` of every
file in the order of `ORDER`; the order also gives the local port numbers, so a new service goes at
the end (a higher number) unless there is a reason.

| Name | Type | Meaning |
|---|---|---|
| `ID` | text | The service name, also its folder name under the stacks folder |
| `LABEL` | text | Name shown to the person |
| `CHANGELOG` | text | Fixed page with the release notes (never a guessed address) |
| `build(shared)` | function | Creates the `catalogue.App`. A value a later service needs goes into `shared` |
| `ORDER` | number, optional | Position (default 100). Must be unique |
| `HOSTNAME` | text, optional | First part of the address (default is `ID`) |
| `enabled(channel)` | function, optional | False when the service is not part of the core for this notification channel |
| `HOMEPAGE` | tuple, optional | `(group, icon, description, position)` of the tile on the Homepage |
| `CREDENTIALS` | tuple, optional | `(user key, password key, fixed user)` for the vault entry |
| `EXPECTED_STATUS` | number, optional | HTTP status `mlsk selftest` expects from the service |
| `RESTART_ORDER` | number, optional | Position when `mlsk restart` starts the services in order |
| `REPORTS_OTHERS` | true, optional | It sends a message for each service that stands still, so after a start without a network it starts last (`src/boot.py`) |
| `STEP` | text, optional | Installer step name of the service (for the progress and the resume) |
| `SERVES_DNS` | true, optional | Names are not resolved while it stands still |
| `logins(name, env, read, root)` | function, optional | `[(entry, (user, password))]` for Vaultwarden, when `CREDENTIALS` cannot say it |
| `CHANGED_LOGINS` | tuple, optional | Entries whose password melSanKel itself changes, so the one in Vaultwarden follows |
| `monitor(address)` | function, optional | What differs from the usual monitor of Uptime Kuma |
| `extra_monitors(host, domain)` | function, optional | `{file name: monitor}` besides the usual one |
| `not_ready(env)` | function, optional | `(sentence, command)` when it cannot start yet, or `None` |
| `before_start()` | function, optional | Runs before every start |
| `EXTRA`, `EXTRA_OF` | text, optional | A service that is there only when it is chosen (`src/extras.py`): the sentence about it, or the service it belongs to |
| `OPTION` | dict, optional | The one question of an extra: `key`, `question`, `link_text`, `link`, `ask`, `called` and `read(text)`, which gives the value and what is wrong |
| `disk_note(answers)` | function, optional | `(folder, sentence)`: the disk where an extra keeps something big, said under it in the list of disks. An empty folder is the disk of the data |
| `MEMORY_GB` | number, optional | Memory that an extra needs with some people at work, on top of the 2 GB of the core |
| `KEEPS`, `SPACE_GIB` | optional | What a person loses with an extra, and the free disk space it needs |
| `CHANGES_ONLY` | true, optional | A big folder: it goes into the backup as changes only (`src/backup_changes.py`) |
| `START_SECONDS` | number, optional | How long a start may take (default 180) |
| `STOP_FIRST` | true, optional | The service is stopped while its data is copied or restored |
| `place(host)` | function, optional | Where to find a service that has no website, for `mlsk list`: the folder for scanners |
| `PORTS`, `DOCKER_ACCESS` | text, optional | What its open ports in the network are for, and why it can control Docker: for the report about the changes (`src/changes_report.py`). A test asks for them when the service has either |

Still outside the file: the one-time setup of Kuma, ntfy and Beszel (`mlsk internal ...`), the
special checks of `mlsk watch` for ntfy and WUD. They stay in `src/cli/` and `src/watch.py`; moving them needs hooks that no
second service uses yet.

## Notification channel (`src/notifiers/<name>.py`)

One file is one way to receive alerts and backup notices. The setup menu (including the "both" choice),
the notes under it and `notifications.notify()` follow the files. The saved choice
(`notifications.channel`) is the `ID` of a file, or `both`.

| Name | Type | Meaning |
|---|---|---|
| `ID` | text | Short key saved in the configuration |
| `LABEL` | text | Name shown in the menu |
| `NOTE` | text | The explanation under the name in the menu; `\n` starts a new line |
| `send(level, title, body, url, topic, silent)` | function | Sends one message; raises `OSError`, `RuntimeError`, `ValueError` or `KeyError` when it fails |
| `ORDER` | number, optional | Position in the menu |
| `WUD_TRIGGERS` | dict | `{trigger: {EVENTS, THRESHOLD, ONDIGEST, texts, values}}`: the notices What's Up Docker sends itself |
| `WUD_OBSOLETE` | tuple | Triggers of earlier versions, removed from the settings |
| `wud_connection(domain)` | function | The settings every trigger needs; raises `RuntimeError` when the channel is not connected |
| `kuma_notification(alone)` | function | The notification for Uptime Kuma, or `None` when another channel is enough |
| `PREPARE`, `MANUAL_STEP`, `FAILED_HINT` | text, optional | For the checklist, for `--plan`, and after a failed test message |

`src/channels.py` knows which channels are chosen (`uses`, `chosen`); nothing else compares the saved word.

`SHOWS_COMMAND` (true or false, optional): a channel without buttons says so, and then the text of a message ends with
`On Telegram: /command` when a command deals with it. ntfy sets it; Telegram has the buttons itself.

Still outside the file: the channel-specific installation (the ntfy service, the bot service of Telegram),
the receiving side (Telegram commands) and a few checks in `mlsk watch` and `mlsk selftest`.

## Telegram bot command (`src/bot_commands/<name>.py`)

One file is one `/command`. The menu of the bot, `/help`, the switches (actions, danger) and the confirmation
buttons follow the files. A file whose name starts with `_` is a helper, not a command. Import `bot_text` for
the shared texts, never `telegram_bot`.

| Name | Type | Meaning |
|---|---|---|
| `ID` | text | The command, without the slash (`restart`) |
| `DESCRIPTION` | text | One line in the menu and in `/help`, no full stop |
| `KIND` | text | `read` (always on), `action` (needs `mlsk telegram bot actions enable`) or `danger` (needs actions and `mlsk telegram bot danger enable`) |
| `run(bot, chat_id, argument)` | function | Answers the command. An action only asks here: it proposes, and the button confirms |
| `ORDER` | number, optional | Position in the menu |
| `NEEDS_IDLE` | true or false, optional | Default true: refused while a backup holds the lock |
| `confirm(bot, argument)`, `execute(bot, argument)` | functions, optional | What the confirmation button shows and what it runs |

The bot gives a file these helpers: `say` (splits a long reply), `resolve` ("Did you mean ...?" for an unknown
name), `choose` (buttons instead of typing) and `propose` (confirmation with a second step for dangerous
things). A button lasts 60 seconds, works once and only for the person who asked.

`dev/tests/test_bot_contract.py` runs the same checks on every file (owner, stranger, switches off, backup lock,
wrong argument, long output), so a new command is tested without writing a test. What the bot may ask of the
device is the `System` class in `src/telegram_bot.py`; the real one is `BotSystem` in `src/cli/telegram.py`.
Not added on purpose: `/app_deploy` and `/app_remove` (the wizard needs a terminal).

## Backup destination (`src/backup_targets/<name>.py`)

The local folder is built in. Every other destination is a file here; the settings, menus, summaries,
the uninstall summary and the `--source` choices follow the files. The shared rclone file helpers are in
`src/rclone_config.py`.

| Name | Type | Meaning |
|---|---|---|
| `ID` | text | Key in the backup settings, e.g. `samba` |
| `LABEL`, `SHORT_LABEL` | text | Long name for menus, short name for lists |
| `CHOICE` | text, optional | The name in the question where the backups go, when it says more than `LABEL` (`Samba share or NAS`) |
| `PREPARE` | text | What to have ready, for the checklist (`a Samba share`) |
| `DEFAULT_RETAIN` | number | How many copies are kept by default |
| `REMOTE_NAME` | text | Section name in the rclone file, always `melsankel_<ID>` |
| `configure(root)` | function | Guided setup of the connection |
| `remote_path(root)` | function | rclone address of the folder with the copies. It must be a folder of this server alone (`backup_settings.device_folder`), because old copies there are deleted |
| `location(folder)` | function | Where the copies are, in words |
| `forget(root)` | function | Removes what the destination keeps besides the rclone section |
| `refresh(root)` | function, optional | Called before every backup, for example to follow a computer that got another address |
| `removal_notes()` | function | Lines shown after the destination was removed |
| `works_note(root)` | function, optional | A sentence shown after the test of the destination succeeded; empty when there is nothing to say |
| `uninstall_action(location)` | function | Own line for the uninstall summary, or `None` for the generic line |
| `ORDER` | number, optional | Position in lists (default 100) |

## Network system (`src/network_systems/<name>.py`)

They are asked in the order of `ORDER`; the first one that knows the interface decides. `src/static_ip.py` applies the plan with a
timer that undoes it, so a file only says what to write and which commands to run.

| Name | Type | Meaning |
|---|---|---|
| `ID` | text | Short name |
| `runs(interface, host)` | function | `True` (it runs the interface), `False` (it runs it, but it cannot be set) or `None` (ask the next one) |
| `plan(new)` | function | A `network_tools.Plan`. Nothing is written here |
| `NEW_FILE` | path | The file it adds, or `MARKER`: the text that marks the change in a file that existed |
| `connection(interface)` | function, optional | What is active now, for the way back |

## Certificate (`src/certificate_ways/<id>.py`)

A domain provider names its way in `CERTIFICATE` (default `letsencrypt`). `src/certificates.py` finds the way of this installation and
tells every program that opens our own addresses what to trust: use `certificates.context()` in Python, `node_environment()` for a
Node.js program on the server and `trusted_in(app)` for a container.

| Name | Type | Meaning |
|---|---|---|
| `ID` | text | The value of `CERTIFICATE` |
| `NPM_PROVIDER` | text | What Nginx Proxy Manager calls such a certificate |
| `FILES` | tuple | Folder below `nginx-proxy-manager` and pattern of the certificate files |
| `step_note(provider)` | function | The line below the heading of step 5 |
| `step(client)` | function | The whole step; it returns when it is finished, or pauses |
| `PAGE` | text, optional | The path on `http://ADDRESS` where a device gets the certificate and the instructions |
| `AUTHORITY` | text, optional | The file that a device needs in order to trust it |
| `renew()` | function, optional | Runs with the checks of the server every five minutes, for a certificate that the proxy cannot renew |

## Access from outside (`src/access_ways/<id>.py`)

In the own network the services work without any of these. The wizard and `mlsk access` offer every way that fits the domain
provider; the settings keep the chosen IDs in `access.outside` (`none` without one). `scripts/access.sh` runs `scripts/access-<ID>.sh`
for each of them; that script skips what is finished and gets `restore` as its second value during a restore.

| Name | Type | Meaning |
|---|---|---|
| `ID`, `LABEL` | text | Key in the settings, name for the person |
| `NOTE` | text | Lines below the name in the wizard |
| `STEP_NOTE` | text | The line below the heading of step 8: how long it takes and what the person does |
| `RESTORE_NOTE` | text | Optional: the same for a restore, only when the person has to do something there again |
| `MANUAL_STEP` | text | What nobody can do for the person, for `--answers` |
| `SECURITY` | tuple | What is open now, why, and the risk, for the report about the changes (`src/changes_report.py`) |
| `PROVIDER` | text, optional | The only domain provider it works with |
| `step()` | function, optional | The part of the script that is written in Python: `mlsk internal access-way ID` |
| `turn_off()` | function, optional | Stops it on this server, for `mlsk access`. Needs `removal` too |
| `removal(domain)` | function, optional | What the person deletes there when it is not used any more |
| `ACCOUNT` | text, optional | The account the person needs before the installation |
| `LINK` | tuple, optional | Name, icon and address of the link on the Homepage |

`dev/tests/test_contract_access_ways.py` checks the new file.

## Domain provider (`src/providers/<name>.py`)

Names the file must declare:

| Name | Type | Meaning |
|---|---|---|
| `ID` | text | Short key stored in the configuration (`domain.provider`), lower case letters and digits |
| `LABEL` | text | Name shown to the person |
| `DOMAIN_EXAMPLE` | text | A valid example domain, shown in questions and errors |
| `CERTIFICATE` | text, optional | The file in `src/certificate_ways/`, default `letsencrypt`. Only that one needs `TOKEN_LABEL`, `SITE`, `token_help`, `npm_certificate_meta` and `redact` |
| `ONLY_PIHOLE` | flag, optional | Only the DNS of this server knows the domain, so every device must use it |
| `full_name(text)` | function, optional | The whole domain when the person types only a part of it |
| `TOKEN_LABEL` | text | What the secret is called when it is asked for |
| `SITE` | text | Where the person finds the domain and the token |
| `domain_ok(name)` | function | True when the name belongs to this provider |
| `domain_help()` | function | Lines shown before the domain is asked |
| `domain_prompt()` | function | The question that asks for the domain |
| `domain_error()` | function | Text when the configuration holds a domain that is not accepted |
| `token_help()` | function | One sentence that says where the token is. `SITE` is shown on the line below it |
| `npm_certificate_meta(token)` | function | The `meta` of the Nginx Proxy Manager certificate request. The token appears only in `dns_provider_credentials` |
| `redact(text)` | function | The text without the token |
| `NOTE` | text, optional | One sentence below its name where the person chooses the provider |
| `domain_steps()`, `DOMAIN_READY`, `DOMAIN_DONE` | function and two texts, optional | How somebody who never used the provider gets the domain; the question before it; the choice below it |
| `MAIL_CONFIRM` | text, optional | What to do when a person has not confirmed the address at the provider yet |
| `MAIL`, `MAIL_TEXT`, `mail_steps()` | dict, text and function, optional | The provider also sends mail for the domain: `server`, `port` and `username`; the line below the choice in `mlsk mail on`; how to get the token |
| `HOME` | text, optional | The page for the link on the Homepage, default is `SITE` |
| `token_steps()` | function, optional | Lines below `SITE`: how to make the token |
| `token_problem(token, domain)` | function, optional | Why the token cannot be used, asked before the certificate is requested; an empty text when it can or when nobody answers. It only reads |
| `set_address(domain, address, token)` | function, optional | The domain and every name below it lead to this address. Empty text when done, otherwise one sentence. A record that melSanKel did not make is never changed |
| `removal(domain)` | function, optional | What the person deletes at the provider after an uninstall |
| `failure_reason(text, domain)` | function, optional | One sentence when the messages of a failed request say that the provider refused, for example a wrong token; otherwise an empty text |

With one provider the wizard does not ask which one. With several it asks once and stores the `ID`.

### Adding a provider

1. Copy `src/providers/duckdns.py` to `src/providers/<name>.py` and change the values.
2. Run `python3 -m unittest tests.test_contract_providers`. It checks the new file.
3. Nginx Proxy Manager must support the provider for the DNS-01 challenge (`npm_certificate_meta`).
