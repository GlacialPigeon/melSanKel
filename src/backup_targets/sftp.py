"""Backup destination: another server or NAS through SFTP, for example at another location. There is no password.

This server has a key of its own; the owner of the other device allows it there. The first time the person compares the fingerprint of
the other device. After that only that device is accepted: when another one answers, nothing is sent."""
import json
import re
import subprocess
import tempfile
from pathlib import Path

import rclone_config
from interaction import ask, choice
from rclone_config import _save
from terminal_format import Progress, blank_line, command_block, heading, status
from terminal_format import output as print

ID = "sftp"
LABEL = "SFTP server"
CHOICE = "Another server or NAS (SFTP)"
SHORT_LABEL = "SFTP"
PREPARE = "another server with SFTP"
DEFAULT_RETAIN = 30
ORDER = 30
REMOTE_NAME = "melsankel_sftp"
RESTORE_CHOICE = "On another server or NAS (SFTP)"
RESTORE_PLACE = "in this folder"
KNOWN = "sftp-known-hosts"
FILES = (KNOWN,)  # besides the rclone file; in the backup, so that a restored server knows the other device
SPACE_CAN_BE_UNKNOWN = True  # some devices do not tell how much is free
CHANGED = "The other device has a new fingerprint. The backup was stopped, somebody else could be answering"
# What rclone says, in words; asked before the general reasons (src/rclone_config.py).
REASONS = (
    (("key mismatch", "key is unknown", "knownhosts"), CHANGED),
    # A server that knows no other way to sign in hangs up, and a new OpenSSH shuts an address out for a while after several tries.
    (("unable to authenticate", "no supported methods remain", "handshake failed: read tcp", "handshake failed: eof", "connection reset"),
     "The other device does not accept the key yet. If you have just allowed it, try again in a minute"),
    (("permission denied", "operation not permitted", "sftp: \"failure\"", "read-only file system"), "The folder cannot be written to"),
    (("no space left", "disk quota"), "The other device is full"),
)


def _targets(root):
    return Path(root) / "_lab/backup-targets.json"


def _data(root):
    return json.loads(_targets(root).read_text())


def remote_path(root):
    """The rclone address of the folder that holds the copies of this server."""
    data = _data(root)
    if not re.fullmatch(r"[a-z0-9-]+_[0-9a-f]+", str(data["folder"])):
        raise ValueError("Invalid SFTP backup folder.")
    return f"{REMOTE_NAME}:{data['sftp_path'].rstrip('/')}/melSanKel_backups/{data['folder']}"


def location(folder):
    """Where the copies are, in words."""
    try:
        return f"{rclone_config.host_of(folder, REMOTE_NAME)}, folder {remote_path(folder).partition(':')[2]}"
    except (OSError, ValueError, KeyError):
        return "melSanKel_backups"


def forget(root):
    path = _targets(root)
    if path.exists():
        from backup_manager import atomic_text
        data = _data(root)
        for name in ("sftp_path", "sftp_public"):
            data.pop(name, None)
        atomic_text(path, json.dumps(data, indent=2) + "\n")
    (Path(root) / "_lab" / KNOWN).unlink(missing_ok=True)


def removal_notes():
    return ["On the other device, remove the key of this server: it ends with melSanKel."]


def uninstall_action(place):
    return f"SFTP server: the backups are still in {place}. Delete them yourself if you do not need them, and remove the key that ends with melSanKel."


# --- the key and the fingerprint ---------------------------------------------------------------------------

def new_key():
    """(private key, public key) of this server for this one purpose."""
    with tempfile.TemporaryDirectory(prefix="melsankel-key-") as folder:
        path = Path(folder) / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "melSanKel", "-f", str(path)], capture_output=True, check=True)
        return path.read_text(), Path(str(path) + ".pub").read_text().strip()


def scan(host, port):
    """[(line for the list of known devices, fingerprint, kind)] of every key that the other device shows."""
    try:
        found = subprocess.run(["ssh-keyscan", "-T", "10", "-p", port, "-t", "ed25519,ecdsa,rsa", host], capture_output=True, text=True, timeout=60, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        found = ""
    lines = [line for line in found.splitlines() if line and not line.startswith("#")]
    if not lines:
        raise RuntimeError(f"{host} does not answer on port {port}")
    result = []
    for line in lines:
        shown = subprocess.run(["ssh-keygen", "-l", "-f", "-"], input=line + "\n", capture_output=True, text=True, check=True).stdout.split()
        result.append((line, shown[1], shown[-1].strip("()")))
    return sorted(result, key=lambda item: ("ED25519", "ECDSA", "RSA").index(item[2]) if item[2] in ("ED25519", "ECDSA", "RSA") else 9)


def _section(host, port, user, private, known):
    return {"type": "sftp", "host": host, "port": port, "user": user, "key_pem": private.strip().replace("\n", "\\n") + "\\n", "known_hosts_file": str(known),
            "shell_type": "none", "disable_hashcheck": "true", "set_modtime": "false"}


def _number(value):
    return None if value.isdigit() and 0 < int(value) < 65536 else "enter a number, usually 22."


def _name(value):
    return None if re.fullmatch(r"[A-Za-z0-9.:-]+", value) and not value.startswith("-") else "enter only the name or the IP address."


def _folder(value):
    return None if ".." not in Path(value).parts and not re.search(r"[\x00-\x1f:]", value) and value.strip("/") else "enter a folder such as /volume1/backups."


def _wait(question):
    """`question` shows two answers; the second one gives up."""
    blank_line()
    for number, text in enumerate(question, 1):
        print(f"  [{number}] {text}")
    blank_line()
    if choice(("1", "2"), yes_no=True) == "2":
        raise RuntimeError("The connection was not set up")
    blank_line()


def connect(last, known, key, attempt):
    """The guided part, for a new destination and for a restore. `last`: what was typed before. `known`: the file for the fingerprint.
    `attempt(section, folder)` uses the connection and raises RuntimeError with the reason. Returns the section and the folder."""
    last["host"] = host = ask("Server", default=last.get("host"), check=_name)
    last["port"] = port = ask("Port", default=last.get("port") or "22", check=_number)
    last["user"] = user = ask("Username", default=last.get("user"))
    last["folder"] = folder = ask("Folder on that device", default=last.get("folder"), check=_folder)
    blank_line()
    with Progress("Asking the other device") as progress:
        try:
            found = scan(host, port)
        finally:
            progress.clear()
    print("  The other device shows this fingerprint:" if len(found) == 1 else "  The other device shows these fingerprints:")
    blank_line()
    command_block(*(finger if len(found) == 1 else f"{finger} ({kind})" for _, finger, kind in found))
    blank_line()
    print("  Compare it with the one on that device.")
    _wait(("It is the same", "Cancel"))
    known.write_text("".join(line + "\n" for line, _, _ in found))
    known.chmod(0o600)
    private, public = key
    print(f"  Allow this key on the other device, for the user {user}:")
    blank_line()
    command_block(public)
    section = _section(host, port, user, private, known)
    while True:
        _wait(("Done, check it", "Cancel"))
        try:
            with Progress("Checking the connection") as progress:
                try:
                    attempt(section, folder)
                finally:
                    progress.clear()
            return section, folder
        except RuntimeError as error:
            status("", str(error), "error")


def configure(root):
    import backup_settings as rules
    root, lab = Path(root), Path(root) / "_lab"
    data = _data(root) if _targets(root).exists() else {}
    old = rclone_config.section(root, REMOTE_NAME)
    last = {"host": old.get("host"), "port": old.get("port"), "user": old.get("user"), "folder": data.get("sftp_path")}
    if last["folder"] == "/":  # this alone is not accepted as an answer
        last["folder"] = "/melSanKel_backups"
    # The key of this server stays the same when the connection is entered again, so it is allowed on the other device already.
    key = (old["key_pem"].replace("\\n", "\n"), data["sftp_public"]) if old.get("key_pem") and data.get("sftp_public") else new_key()

    def base(folder):
        return rules.without_own_folders(folder) or "."  # a folder in the home of the user

    def attempt(section, folder):
        _save(root, REMOTE_NAME, section)
        rclone_config.run(root, "mkdir", f"{REMOTE_NAME}:{base(folder).rstrip('/')}/melSanKel_backups")

    heading("SFTP SERVER")
    _, folder = connect(last, lab / KNOWN, key, attempt)
    data["sftp_path"], data["sftp_public"] = base(folder), key[1]
    data.setdefault("folder", rules.own_folder(root))
    path = _targets(root)
    path.write_text(json.dumps(data, indent=2) + "\n")
    path.chmod(0o600)


def open_for_restore(last, private):
    """The connection for a restore on a new server. That server has no key yet, so the other device must allow a new one."""
    result = {}

    def attempt(section, folder):
        config = private / "attempt.conf"
        config.touch(mode=0o600)
        config.write_text("[share]\n" + "".join(f"{name} = {value}\n" for name, value in section.items()))
        done = subprocess.run(["rclone", "--config", str(config), "lsf", "--max-depth", "1", "share:" + folder, "--contimeout", "15s", "--retries", "1"],
                              capture_output=True, text=True, check=False)
        if done.returncode:
            raise RuntimeError(rclone_config.reason(done.stderr, section["host"], REASONS))
        result.update(section=section, base=folder.rstrip("/"))

    heading("SFTP SERVER")
    if "key" not in last:
        last["key"] = new_key()
    try:
        connect(last, private / KNOWN, last["key"], attempt)
    except RuntimeError as error:
        raise ValueError(str(error) + ".") from None
    return result["section"], result["base"], last["host"], REASONS
