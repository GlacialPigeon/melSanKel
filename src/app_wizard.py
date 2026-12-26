"""Beginner-friendly input collection for persistent user application drafts.

This module asks questions only. It does not write files or start Docker.
The caller validates again and saves atomically under the global lock.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from pathlib import Path

from app_image import validate_image_ref
from app_import import inspect_compose
import app_review
import app_risk
import devices
from app_manifest import DEFAULT_GROUP, PLAIN_ICON, SLUG_RE, description_problem, group_problem, icon_name, icon_problem
from homepage_sync import GROUPS
from interaction import ask, choice
from terminal_format import Progress, blank_line, columns, heading
from terminal_format import output as print


def _slug_from_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _port_check(value: str) -> str | None:
    if not value.isdecimal() or not 1 <= int(value) <= 65535:
        return "enter a number from 1 to 65535"
    return None


COMPOSE_NAMES = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")

# (key, name in the summary, question, needs a web address)
INTEGRATION_QUESTIONS = (
    ("kuma", "Uptime Kuma", "Should Uptime Kuma alert you when its web address stops answering?", True),
    ("homepage", "Homepage", "Should Homepage show a link to it?", True),
    ("wud", "update notices", "Should What's Up Docker tell you about new versions?", False),
    ("notifications", "messages", "Do you want a message when you start, stop or restart it?", False),
)


def _menu(question: str, *options: str, cancel: bool = False) -> str:
    """One question with its numbered answers; `cancel` adds [0]. The question may have several lines."""
    blank_line()
    print("  " + question)
    blank_line()
    for number, label in enumerate(options, 1):
        print(f"  [{number}] {label}")
    if cancel:
        print("  [0] Cancel")
    blank_line()
    return choice(tuple(str(number) for number in range(1, len(options) + 1)) + (("0",) if cancel else ()), yes_no=options == ("Yes", "No"))


def compose_file_in(path: str) -> Path | None:
    """The Compose file of a folder (or the file itself when the person gave one)."""
    target = Path(path).expanduser()
    if target.is_file():
        return target
    if target.is_dir():
        for name in COMPOSE_NAMES:
            if (target / name).is_file():
                return target / name
    return None


def _folder_problem(value: str) -> str | None:
    """Why a folder cannot be imported, in words; None when it can."""
    from app_deploy import deployment_preflight
    from app_manifest import ManifestError
    from app_tree import extra_files, reserved_in
    source = compose_file_in(value)
    if source is None:
        return "there is no compose.yaml in it"
    try:
        inspect_compose(source)
        clash = reserved_in(source.parent, source.name)
        if clash:
            return "the folder uses a name that melSanKel needs (" + ", ".join(clash) + "); rename it first"
        extra_files(source.parent, also_skip=(source.name,))
        blockers = deployment_preflight(source)["blockers"]
    except (OSError, ValueError, ManifestError) as error:
        return str(error) if isinstance(error, ManifestError) else "the folder cannot be read (" + type(error).__name__ + ")"
    return "; ".join(blockers) if blockers else None


def _ask_env() -> dict:
    values = {}
    blank_line()
    print("  Settings of the application, if it needs any. They are saved in a private file (.env).")
    while True:
        line = ask("Setting as NAME=value (Enter to go on)", optional=True,
                   check=lambda value: None if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", value) else "write it as NAME=value")
        if not line:
            return values
        key, _, value = line.partition("=")
        values[key] = value


def _ask_integrations(use_web: bool) -> dict | None:
    if _menu("What should melSanKel do for it?",
             "Everything (recommended): alerts, a link on Homepage, update notices, messages" if use_web
             else "Everything (recommended): update notices and messages", "Let me choose") == "1":
        return None
    result = {}
    for key, _, question, needs_web in INTEGRATION_QUESTIONS:
        if use_web or not needs_web:
            result[key] = _menu(question, "Yes", "No") == "1"
    if not result.get("homepage", True) or not use_web:
        result.setdefault("homepage", False)
    return result


def _icon_answer(value: str, opener=urllib.request.urlopen) -> str | None:
    """Why this icon cannot be used. Homepage shows nothing for a name that does not exist, so it is looked for where the browser gets it;
    what cannot be checked (no internet) is not refused."""
    name = icon_name(value)
    problem = icon_problem(name)
    if problem:
        return problem
    plain, _, kind = name.rpartition(".") if name.endswith((".svg", ".png", ".webp")) else (name, "", "")
    places = {"mdi-": "npm/@mdi/svg@latest/svg/{}.svg", "si-": "npm/simple-icons@latest/icons/{}.svg", "sh-": "gh/selfhst/icons@main/{kind}/{}.{kind}"}
    prefix = next((start for start in places if plain.startswith(start)), "")
    path = places.get(prefix, "gh/homarr-labs/dashboard-icons/{kind}/{}.{kind}").format(plain.removeprefix(prefix), kind=kind or "png")
    request = urllib.request.Request("https://cdn.jsdelivr.net/" + path, method="HEAD", headers={"User-Agent": "melSanKel"})
    try:
        with opener(request, timeout=5):
            return None
    except urllib.error.HTTPError as error:
        return "there is no icon with this name" if error.code == 404 else None
    except (OSError, ValueError):
        return None


def _ask_homepage(others=()) -> dict:
    """Its group, icon and description on Homepage. `others`: the groups of the applications that are there already."""
    names = list(dict.fromkeys([DEFAULT_GROUP, *GROUPS, *sorted(filter(None, others))]))
    answer = int(_menu("In which group on Homepage?", f"{DEFAULT_GROUP} (recommended)", *names[1:], "A new group"))
    blank_line()
    group = names[answer - 1] if answer <= len(names) else ask("Name of the new group", check=group_problem)
    print("  Icons and their names: https://dashboardicons.com")
    icon = ask("Icon, for example nextcloud (Enter for a plain one)", optional=True, check=_icon_answer)
    description = ask("Short description, for example Files and photos (Enter = none)", optional=True, check=description_problem)
    return {"group": group, "icon": icon_name(icon) or PLAIN_ICON, "description": description or ""}


def _review(document: dict, found: list[str]) -> bool:
    """What melSanKel cannot check is read by the person. What could take over the whole server has a question of its own."""
    if len(app_risk.high(found)) < len(found):
        blank_line()
        print("  It uses things that melSanKel cannot check for you. Please read them:")
        blank_line()
        app_review.show_other(document, found)
        if _menu("Is everything here as you want it?", "Yes, go on", "Cancel") == "2":
            return False
    if app_risk.high(found):
        blank_line()
        print("  HIGH RISK")
        print("  With these settings it can read and change the whole server, also the passwords of the other services:")
        blank_line()
        app_review.show_high(document, found)
        return _menu("Go on only if you wrote it yourself or fully trust where it comes from.",
                     "Cancel", "I understand the risk, go on") == "2"
    return True


def _folder_hints(source: Path | None) -> list[str]:
    """The folders directly inside the application folder, as ideas for what to leave out of the backup."""
    if source is None:
        return []
    try:
        return sorted(item.name for item in Path(source).parent.iterdir()
                      if item.is_dir() and not item.is_symlink() and not item.name.startswith("."))
    except OSError:
        return []


def _ask_backup(source: Path | None) -> dict:
    """The full backup of this application: everything, everything except some folders, or nothing.

    Returns {"include": bool, "exclude": [paths]}. The paths are relative to the application folder.
    """
    answer = _menu("What of it goes into the full backup?", "Everything in its folder (recommended)",
                   "Everything except folders I choose, such as downloads or caches", "Nothing")
    if answer == "1":
        return {"include": True, "exclude": []}
    if answer == "3":
        return {"include": False, "exclude": []}
    blank_line()
    hints = _folder_hints(source)
    if hints:
        print("  Folders in it: " + ", ".join(hints))
    print("  It is stopped while its folder is copied, so a big folder means a longer pause.")
    print("  Docker volumes and folders outside its own folder cannot be left out here.")
    chosen: list[str] = []
    while True:
        line = ask("Folder to leave out (Enter to go on)", optional=True, check=_exclude_problem)
        if not line:
            break
        chosen.append(line)
    from backup_selection import validate_exclude
    exclude = validate_exclude(chosen)
    return {"include": True, "exclude": exclude}


def _exclude_problem(value: str) -> str | None:
    from backup_selection import SelectionError, validate_exclude
    try:
        validate_exclude([value])
    except SelectionError as error:
        return str(error).removeprefix("backup.exclude: ")
    return None


def backup_text(include: bool, exclude: list[str]) -> str:
    if not include:
        return "nothing"
    return "everything except " + ", ".join(exclude) if exclude else "everything"


NAME_RULE = "use lowercase letters, digits and single hyphens"


def _device_problem(value: str, server: str) -> str | None:
    try:
        devices.parse(value, server)
    except ValueError as error:
        return str(error)
    return None


def _collect_device(domain: str, taken, hosts, groups, server: str) -> dict:
    """A device that is there already: it only gets an address, and when wanted a monitor and a link."""
    blank_line()
    name = ask("Name of the device")
    slug = ask(f"The part of its address before .{domain}" if domain else "The first part of its address", default=_slug_from_name(name) or None,
               check=lambda value: NAME_RULE if not SLUG_RE.fullmatch(value) else
               "this address is taken already, choose another one" if value in taken or f"{value}.{domain}" in hosts else None)
    while True:
        target = devices.parse(ask("Its address now, for example http://192.168.1.50:5000", check=lambda value: _device_problem(value, server)), server)
        with Progress("Looking for the device") as progress:
            there = devices.answers(target)
            progress.clear()
        if there or _menu(devices.where(target) + " does not answer. Is the device on?", "Write the address again", "Add it all the same") == "2":
            break
        blank_line()
    questions = {key: question for key, _, question, _ in INTEGRATION_QUESTIONS}
    kuma = _menu(questions["kuma"], "Yes", "No") == "1"
    homepage = _ask_homepage(groups) if _menu(questions["homepage"], "Yes", "No") == "1" else None
    return {"name": name, "slug": slug, "subdomain": slug, **target, "kuma": kuma, "homepage": homepage}


def collect(domain: str = "", taken=(), hosts=(), groups=(), server: str = "") -> dict:
    """Ask everything. `start` in the answer: whether it is started right away. Nothing is saved here.

    `taken` and `hosts` are the short names and the addresses that exist already: said at the question, not after the last one.
    `groups`: the groups on Homepage that the other applications have. `server`: the address of this server.
    """
    heading("ADD AN APPLICATION")
    mode = _menu("Where does it come from?", "A Docker image (one container)",
                 "A folder with a Compose file (compose.yaml, .env and its other files)",
                 "A device in your network with a web page, such as a NAS", cancel=True)
    if mode == "0":
        return {"cancelled": True}
    if mode == "3":
        return {"mode": "device", **_collect_device(domain, taken, hosts, groups, server)}
    blank_line()
    name = ask("Name of the application")
    default_slug = _slug_from_name(name)
    slug = ask("Short name for its folder and the commands", default=default_slug or None,
               check=lambda value: NAME_RULE if not SLUG_RE.fullmatch(value) else
               "this name is taken already, choose another one" if value in taken else None)
    service = None
    image = None
    source = None
    data_path = None
    env = {}
    accept_review = False
    if mode == "1":
        image = ask("Docker image and version, for example nginx:1.29",
                    check=lambda value: _invalid_image(value))
        data_path = ask("Folder in the container where it keeps its data, for example /data (Enter = none)",
                        optional=True, check=_invalid_data_path) or None
        env = _ask_env()
    else:
        folder = ask("Its folder on this server",
                     check=_folder_problem)
        source = str(compose_file_in(folder))
        found = inspect_findings(Path(source))
        if (Path(source).parent / ".env").is_file():
            print("  Its .env is copied too and stays private.")
        if found:
            if not _review(inspect_compose(Path(source)), found):
                return {"cancelled": True}
            accept_review = True
    use_web = _menu("Does it have a web page?", "Yes", "No") == "1"
    port = None
    subdomain = None
    if use_web:
        if mode == "2":
            available = sorted(inspect_compose(Path(source))["services"])
            service = available[0] if len(available) == 1 else available[int(_menu("Which service has the web page?", *available)) - 1]
        blank_line()
        known = app_review.web_port(inspect_compose(Path(source))["services"][service]) if source else None
        port = int(ask("Port of the web page inside the container", default=str(known) if known else None, check=_port_check))
        subdomain = ask(f"The part of its address before .{domain}" if domain else "The first part of its address", default=slug,
                        check=lambda value: NAME_RULE if not SLUG_RE.fullmatch(value) else
                        "this address is taken already, choose another one" if f"{value}.{domain}" in hosts else None)
    integrations = _ask_integrations(use_web)
    homepage = _ask_homepage(groups) if use_web and (integrations or {}).get("homepage", True) else None
    # An image without a folder for its data has only its settings to copy: there is nothing to choose.
    backup = _ask_backup(Path(source) if source else None) if source or data_path else {"include": True, "exclude": []}
    if not backup["include"]:
        integrations = {**(integrations or {}), "backup": False}
    request = {"mode": "image" if mode == "1" else "compose",
               "name": name, "slug": slug,
               "image": image, "source": source,
               "service": service, "port": port, "subdomain": subdomain,
               "data_path": data_path, "env": env,
               "include_folder": mode == "2", "accept_review": accept_review,
               "integrations": integrations, "homepage": homepage, "backup_exclude": backup["exclude"]}
    wanted = [label for key, label, _, needs_web in INTEGRATION_QUESTIONS
              if (use_web or not needs_web) and (integrations is None or integrations.get(key, True))]
    heading("SUMMARY")
    columns([("Application", name), ("Short name", slug), ("Source", image or source),
             *([("Address", "https://" + subdomain + ("." + domain if domain else "")),
                ("Web page", (f"{service}, " if service else "") + f"port {port}")] if use_web else [("Address", "none, it has no web page")]),
             ("melSanKel adds", ", ".join(wanted) or "nothing"), *([("Homepage group", homepage["group"])] if homepage else []),
             *([("Description", homepage["description"])] if homepage and homepage["description"] else []), ("Full backup", backup_text(backup["include"], backup["exclude"]))])
    answer = _menu("Add it?", "Yes, and start it now", "Yes, I will start it later", cancel=True)
    if answer == "0":
        return {"cancelled": True}
    return {**request, "start": answer == "1"}


def inspect_findings(source: Path) -> list[str]:
    from app_deploy import deployment_preflight
    return deployment_preflight(source)["findings"]


def _invalid_data_path(value: str) -> str | None:
    if (not value.startswith("/") or ".." in value.split("/") or ":" in value or re.search(r"\s", value)):
        return "write the whole path, for example /data"
    return None


def _invalid_image(value: str) -> str | None:
    try:
        validate_image_ref(value)
    except ValueError as error:
        return str(error)
    return None
