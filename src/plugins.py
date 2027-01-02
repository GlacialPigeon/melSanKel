"""Plugin loader: one folder per kind, one .py file per plugin.

A plugin is a module in `src/<kind>/`. It declares what it is through plain module-level names
(see dev/plugins.md). The loader finds the files, imports them and checks every declared name
against the interface of its kind. A broken plugin stops the program with the file name and the
reason. It is never skipped silently.

Adding a service, a domain provider, a notification channel or a backup target is one new file in
the matching folder: nothing else has to be edited.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

BASE = Path(__file__).resolve().parent


_LOADED: dict[Path, ModuleType] = {}  # one import per file


class PluginError(RuntimeError):
    """A plugin file that cannot be used. The message names the file and the reason."""


# What each kind of plugin must declare. A value is a type (the name must hold such a value) or
# `callable` (the name must be a function). Names in OPTIONAL may be missing.
INTERFACES: dict[str, dict] = {
    # Domain provider: how a domain name is checked and how the HTTPS certificate is proven.
    "providers": {
        "required": {
            "ID": str,                 # short key stored in the configuration, e.g. "duckdns"
            "LABEL": str,              # name shown to the person, e.g. "DuckDNS"
            "DOMAIN_EXAMPLE": str,     # example of a valid domain, e.g. "mylab.duckdns.org"
            "domain_ok": callable,     # (name) -> bool
            "domain_help": callable,   # () -> list of text lines shown before the domain is asked
            "domain_prompt": callable,  # () -> the question that asks for the domain
            "domain_error": callable,  # () -> text when the domain is not accepted
        },
        "optional": {
            "NOTE": str,               # one sentence below its name, where the person chooses the provider
            "ORDER": int,              # place in that list, see _order
            "CERTIFICATE": str,        # the file in src/certificate_ways/, default is Let's Encrypt; that one needs the next five
            "TOKEN_LABEL": str,        # what the secret is called when it is asked for
            "SITE": str,               # address where the person finds the domain and the token
            "token_help": callable,    # () -> where the token is; SITE is shown on the next line
            "npm_certificate_meta": callable,  # (token) -> dict for the NPM certificate request
            "redact": callable,        # (text) -> text without the token
            "RENEWED": bool,           # the domain is paid for and ends when nobody renews it (`mlsk handover`)
            "ONLY_PIHOLE": bool,       # only the DNS of this server knows the domain, so every device must use it
            "full_name": callable,     # (text) -> the whole domain, when the person types only a part of it
            "domain_steps": callable,  # () -> list of text lines: how to get the domain; needs the next two
            "DOMAIN_READY": str,       # the question before it, "Yes" goes on without the steps
            "DOMAIN_DONE": str,        # the choice below the steps
            "MAIL": dict,              # server, port and username when it also sends mail for the domain (`mlsk mail on`); needs the next two
            "MAIL_CONFIRM": str,       # what to do when a person has not confirmed the address there yet, optional
            "MAIL_TEXT": str,          # one line below the choice
            "mail_steps": callable,    # () -> list of text lines, an address alone on its line is a link: how to get the token for it
            "HOME": str,               # page for the link on the Homepage, default is SITE
            "token_steps": callable,   # () -> list of text lines below SITE: how to make the token
            "token_problem": callable,  # (token, domain) -> why it cannot be used, asked before the certificate, or ''
            "CAN_BE_IN_USE": bool,     # the domain can have a website or mail already; needs `follow_names`, and `names` in `set_address`
            "follow_names": callable,  # (domain, address, token, hosts, gone, {open host: address of its tunnel}) -> (hosts of somebody else, problem or '') (src/shared_domain.py)
            "set_address": callable,   # (domain, address, token) -> '' or why the domain does not lead to this server
            "removal": callable,       # (domain) -> what a person deletes there after the removal of melSanKel
            "failure_reason": callable,  # (text, domain) -> one sentence when the provider itself refused, or ''
        },
    },
    # Where the HTTPS certificate comes from, and step 5 of the installation.
    "certificate_ways": {
        "required": {
            "ID": str,
            "NPM_PROVIDER": str,       # what Nginx Proxy Manager calls such a certificate
            "FILES": tuple,            # (folder below nginx-proxy-manager, pattern) of the certificate, for its end
            "step_note": callable,     # (provider) -> the line below the heading of step 5
            "step": callable,          # (NPM client) -> the whole step; it pauses or returns when it is finished
        },
        "optional": {
            "PAGE": str,               # path on http://ADDRESS where a device gets what it needs in order to trust it
            "AUTHORITY": str,          # file below nginx-proxy-manager that programs need in order to trust it
            "renew": callable,         # () -> renews it when it is time; runs with every `mlsk watch`
        },
    },
    # Access from outside the own network.
    "access_ways": {
        "required": {
            "ID": str,                 # short key stored in the configuration (access.outside); scripts/access-<ID>.sh sets it up
            "LABEL": str,              # name shown to the person
            "NOTE": str,               # what it means, where the person chooses
            "MANUAL_STEP": str,        # what the installation cannot do alone, for `--plan`
            "STEP_NOTE": str,          # the line below the heading of step 8
            "SECURITY": tuple,         # (what is open now, why, the risk), for the report about the changes (src/changes_report.py)
        },
        "optional": {
            "ORDER": int,
            "PROVIDER": str,           # works only with a domain of this provider
            "RESTORE_NOTE": str,       # the same line for a restore, only when the person has to do something there again
            "step": callable,          # () -> the part of its script that is written in Python (`mlsk internal access-way ID`)
            "turn_off": callable,      # () -> stops it on this server, returns a note or nothing; needs `removal` too
            "removal": callable,       # (domain) -> what a person deletes there when it is not used any more
            "CHANGE": tuple,           # (choice, explanation) in the menu of `mlsk access` when something is open; `step` asks what changes
            "OFF": tuple,              # (choice, explanation) there for `turn_off`
            "open_names": callable,    # () -> names of the services that are open to the internet now
            "publishable": callable,   # (apps, domain) -> what it can open to the internet, chosen one by one
            "ACCOUNT": str,            # the account to have ready, when it is another one than that of the domain
            "LINK": tuple,             # (name, icon, address) for the Homepage
            "LEAVES": tuple,           # (text with {who}, address): what is left to do there when a person leaves (mlsk people)
        },
    },
    # Network system: how one of them recognises its interface, and the file and the commands that fix the address.
    "network_systems": {
        "required": {
            "ID": str,                 # e.g. "netplan"
            "runs": callable,          # (interface, host) -> True (runs it), False (runs it, cannot be set) or None (another system)
            "plan": callable,          # (new values) -> network_tools.Plan; nothing is written
        },
        "optional": {
            "ORDER": int,              # who is asked first
            "NEW_FILE": Path,          # the file it adds; none when it changes one that exists
            "MARKER": str,             # what marks the change in a file that existed
            "connection": callable,    # (interface) -> name of what is active now, for the way back
        },
    },
    # Core service: one Compose project of the core. `build(shared)` creates its catalogue.App.
    "services": {
        "required": {
            "ID": str,                 # the service name, also the folder name under the stacks folder
            "LABEL": str,              # name shown to the person
            "CHANGELOG": str,          # fixed page with the release notes
            "build": callable,         # (shared: dict) -> None; creates the App, may put values in `shared`
        },
        "optional": {
            "ORDER": int,              # position; the order also gives the local port numbers
            "EXTRA": str,              # optional service (src/extras.py): the sentence about it where the person chooses
            "EXTRA_OF": str,           # optional service that belongs to another one and has a command of its own
            "OPTION": dict,            # the one question of an extra: key, question, link_text, link, ask, called, read (text -> (value, problem)); or key, read and choose (() -> value), which asks by itself; summary (value -> text) for the page before the installation
            "MEMORY_GB": (int, float),  # memory that an extra needs with some people at work, on top of the core
            "SPACE_GIB": int,          # free disk space that an extra needs before it is added
            "kept_in": callable,       # (root) -> the folder of that, when it is not the folder of the service
            "delete_data": callable,   # (root) -> None; deletes that folder
            "LEFT_BEHIND": tuple,      # (where, what to do): what is left on other devices after the removal
            "NOT_IN_BACKUP": tuple,    # folders inside the container that the backup of the server leaves out
            "INSTALLED_TEXT": tuple,   # sentences after `mlsk extra add`
            "INSTALLED_NEXT": tuple,   # (sentence, command) after `mlsk extra add`
            "Accounts": type,          # the accounts of the people (src/accounts.py): existing, prepare, create, open, change, close, delete
            "KEEPS": str,              # what a person loses with it ("documents"), asked before it is removed
            "CHANGES_ONLY": bool,      # its folder can be big: it goes into the backup as changes only (backup_changes.py)
            "START_SECONDS": int,      # how long a start may take, default is 180
            "HOSTNAME": str,           # first part of the address, default is ID
            "enabled": callable,       # (channel, IDs of the chosen ways from outside) -> bool; False when the service is not part of the core
            "HOMEPAGE": tuple,         # (group, icon, description, position) of its entry on the Homepage; none = no entry
            "CREDENTIALS": tuple,      # (user key, password key, fixed user) in its .env, for the copy in Vaultwarden
            "EXPECTED_STATUS": tuple,  # HTTP statuses that mean it is healthy (default: the usual ones)
            "RESTART_ORDER": int,      # position when the services start again after a backup
            "REPORTS_OTHERS": bool,    # it sends a message for each service that stands still, so it waits while the server has no network after a start (boot.py)
            "STEP": str,               # installation step that starts it (dns-core, core, monitoring, ...)
            "FROM_OUTSIDE": str,       # it may be opened to the internet; the text is where a person turns on two-factor authentication in it
            "TAKEN_FOR": str,          # browsers can mark its page as dangerous by mistake when it is on the internet; one sentence
            "DOCKER_ACCESS": str,      # it can control Docker: "to install updates" (src/changes_report.py)
            "HSTS": bool,              # browsers remember that its address is only for HTTPS; the service itself asks for it
            "place": callable,         # (address of the server) -> where to find it, when it has no website
            "PORTS": str,              # what its open ports in the network are for: "backups of the computers"
            "MAIL_SENDER": str,        # it sends mail: the setting in its .env that holds the address of the sender
            "SETTINGS": tuple,         # folders with settings; files beside compose.yaml always are, other folders are data
            "after_restore": callable,  # (host) -> None; after the restore of this service alone
            "SERVES_DNS": bool,        # names are not resolved while it stands still
            "FOR_IT": tuple,           # (position, what to know about it): a person with the role `it` may get its login (mlsk people)
            "change_password": callable,  # (new) -> None: a new password in the service and its .env, or an error and the old one (service_password.py)
            "logins": callable,        # (name, own .env, read .env of a service, stacks folder) -> [(entry name, (user, password))], when CREDENTIALS cannot say it
            "CHANGED_LOGINS": tuple,   # entries whose password melSanKel itself changes, so the one in Vaultwarden follows
            "monitor": callable,       # (address) -> what differs from the usual monitor of Uptime Kuma
            "extra_monitors": callable,  # (host, domain) -> {file name: monitor} besides the usual one
            "not_ready": callable,     # (own .env) -> (sentence, command) when it cannot start yet, or None
            "after_start": callable,   # () -> None; after every start with `mlsk start` and at the installation; skips what is done
            "people_changed": callable,  # (root) -> None; the list of people was saved (`mlsk people`)
            "group_stays": callable,   # (data, name) -> what of a removed group is still there, or "" (mlsk people)
            "installed_note": callable,  # (root) -> [(name, text)] below INSTALLED_TITLE after `mlsk extra add`
            "INSTALLED_TITLE": str,
            "EXTRA_ORDER": int,        # position in the question of the extras, default is ORDER
            "watch": callable,         # (root, now, Reading) -> readings of its own for `mlsk watch`; the group is in watch.TEXT
            "before_start": callable,  # () -> None; runs before every start
            "STOP_FIRST": bool,        # stops before the others during a backup or restore
        },
    },
    # Notification channel: where alerts and notices are sent.
    "notifiers": {
        "required": {
            "ID": str,                 # short key stored in the configuration (notifications.channel), e.g. "ntfy"
            "LABEL": str,              # name shown to the person
            "NOTE": str,               # one sentence about the channel, shown when the person chooses
            "send": callable,          # (level, title, body, url, topic, silent) -> None; raises when it fails
            "WUD_TRIGGERS": dict,      # {trigger: EVENTS, THRESHOLD, ONDIGEST, texts, values}: the notices What's Up Docker sends itself
            "WUD_OBSOLETE": tuple,     # triggers of earlier versions, removed from the settings
            "wud_connection": callable,  # (domain) -> the settings every trigger needs; raises RuntimeError when it is not connected
            "kuma_notification": callable,  # (alone) -> the notification for Uptime Kuma, or None when another channel is enough
        },
        "optional": {
            "ORDER": int,
            "PREPARE": str,            # what the person has to have ready, for the checklist
            "MANUAL_STEP": str,        # what the installation cannot do alone, for `--plan`
            "FAILED_HINT": str,        # what `mlsk selftest --notify` adds when the message was not delivered
            "SHOWS_COMMAND": bool,     # True: the text names the Telegram command that deals with the message (a channel without buttons)
        },
    },
    # Backup destination besides the local folder. Copies go to it with rclone.
    "backup_targets": {
        "required": {
            "ID": str,                 # short key stored in the backup settings, e.g. "samba"
            "LABEL": str,              # long name shown in menus
            "SHORT_LABEL": str,        # short name for lists and summaries
            "PREPARE": str,            # what to have ready, in the checklist ("a Samba share")
            "DEFAULT_RETAIN": int,     # how many copies are kept by default
            "REMOTE_NAME": str,        # section name in the rclone file, e.g. "melsankel_samba"
            "configure": callable,     # (root) -> None; guided setup of the connection
            "remote_path": callable,   # (root) -> rclone address of the folder with the copies
            "location": callable,      # (folder) -> where the copies are, in words
            "forget": callable,        # (root) -> None; removes what the target keeps besides the rclone section
            "removal_notes": callable,  # () -> lines shown after the destination was removed
            "uninstall_action": callable,  # (location) -> line for the uninstall summary, or None for the generic one
        },
        "optional": {
            "ORDER": int,
            "CHOICE": str,             # the name in the question where the backups go, when it says more than LABEL
            "FILES": tuple,            # files in _lab that belong to it and are in every backup
            "REASONS": tuple,          # ((words of rclone, sentence), ...), looked at before the general ones
            "SPACE_CAN_BE_UNKNOWN": bool,  # a device that does not tell its free space is no error
            "refresh": callable,       # (root) -> None; before every backup
            "works_note": callable,    # (root) -> a sentence after the test succeeded, or an empty text
            "RESTORE_CHOICE": str,     # a restore on a new server can fetch the backup from here: the name in its question
            "RESTORE_PLACE": str,      # "no complete backup was found ..."
            "open_for_restore": callable,  # (typed before, private folder) -> (rclone section, folder, host, reasons); ValueError says what is wrong
        },
    },
    # Telegram bot command: one file is one command of the bot (/help, /status, /restart ...).
    "bot_commands": {
        "required": {
            "ID": str,                 # the command without the slash: lower case letters, digits and underscore
            "DESCRIPTION": str,        # one line for the menu of Telegram and for /help
            "KIND": str,               # read (always on), action (needs actions on) or danger (needs the danger switch too)
            "run": callable,           # (bot, chat_id, argument) -> reply text (HTML) or None when the command sent its own message
        },
        "optional": {
            "ORDER": int,              # position in the menu and /help
            "NEEDS_IDLE": bool,        # an action refuses to start while a backup holds the lock (default True)
            "confirm": callable,       # (bot, argument) -> Proposal, or a text that says why nothing can be done
            "execute": callable,       # (bot, argument) -> (ok, text); runs after the confirmation
        },
    },
}


def _check(path: Path, module: ModuleType, kind: str) -> None:
    spec = INTERFACES[kind]
    for name, want in spec["required"].items():
        if not hasattr(module, name):
            raise PluginError(f"{path}: missing '{name}' (a {kind[:-1]} plugin must declare it)")
        value = getattr(module, name)
        if want is callable:
            if not callable(value):
                raise PluginError(f"{path}: '{name}' must be a function")
        elif not isinstance(value, want) or (want is str and not value.strip()):
            raise PluginError(f"{path}: '{name}' must be a non-empty {want.__name__}")
    for name, want in spec["optional"].items():
        if hasattr(module, name):
            value = getattr(module, name)
            if (want is callable and not callable(value)) or (want is not callable and not isinstance(value, want)):
                raise PluginError(f"{path}: '{name}' has the wrong type")


def _import(path: Path, kind: str) -> ModuleType:
    name = f"{kind}.{path.stem}"
    if path in _LOADED:
        return _LOADED[path]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise PluginError(f"{path}: cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as error:  # a plugin may fail in any way; the person sees which file and why
        raise PluginError(f"{path}: {type(error).__name__}: {error}") from error
    _LOADED[path] = module
    return module


def load(kind: str, folder: Path | None = None) -> list[ModuleType]:
    """All plugins of one kind, in the order of their ORDER (default 100), then by file name.

    `folder` is for tests: it replaces `src/<kind>/`."""
    if kind not in INTERFACES:
        raise PluginError(f"unknown plugin kind '{kind}'")
    root = folder if folder is not None else BASE / kind
    if not root.is_dir():
        return []
    found = []
    for path in sorted(root.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = _import(path, kind)
        _check(path, module, kind)
        found.append((getattr(module, "ORDER", 100), path.name, module))
    ids = [getattr(m, "ID", None) for _, _, m in found]
    seen = set()
    for (_, filename, _), plugin_id in zip(found, ids):
        if plugin_id is not None:
            if plugin_id in seen:
                raise PluginError(f"{root / filename}: the id '{plugin_id}' is already used by another plugin")
            seen.add(plugin_id)
    return [module for _, _, module in sorted(found, key=lambda item: (item[0], item[1]))]


def get(kind: str, plugin_id: str) -> ModuleType:
    """The plugin of this kind with this id, or a PluginError that lists the ones that exist."""
    modules = load(kind)
    for module in modules:
        if getattr(module, "ID", None) == plugin_id:
            return module
    known = ", ".join(str(getattr(m, "ID", m.__name__)) for m in modules) or "none"
    raise PluginError(f"no {kind[:-1]} '{plugin_id}' (available: {known})")


def check_all() -> None:
    """Load every plugin of every kind. Called at program start: a broken file stops the program there."""
    for kind in INTERFACES:
        load(kind)


def stop_if_broken() -> None:
    """For entry points: print the problem and exit with status 1 instead of a traceback."""
    try:
        check_all()
    except PluginError as error:
        from terminal_format import error as show_error
        show_error(f"A plugin file is broken, so melSanKel does not start: {error}")
        raise SystemExit(1) from None
