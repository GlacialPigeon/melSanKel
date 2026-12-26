#!/usr/bin/env python3
"""`bash install.sh status`: the ten steps the owner sees, not the internal phase names (R11, T21).

A step is DONE when all of its phases are done, STALE when a phase was done for settings that have
changed since (it is repeated by `bash install.sh continue`), IN PROGRESS when some phases are done,
and PENDING otherwise. The words stay inside: a person sees a mark and, where it is needed, a few words. The phase names stay in the installation log.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import channels  # noqa: E402

STEP_NAMES = (
    "Check this server", "Install the system", "Connect Tailscale", "Start DNS and the proxy",
    "Set up network access", "Get the HTTPS certificate", "Start the core services",
    "Create your accounts", "Set up backups", "Finish")


def step_phases(channel: str) -> list[list[str]]:
    """The phases of every step, for the chosen notification channel."""
    ntfy = channels.uses(channel, "ntfy")
    telegram = channels.uses(channel, "telegram")
    return [
        ["preflight"],
        ["system", "tailscale", "vault-cli", "images"],
        ["tailscale-route"],
        ["generate", "dns-core"],
        ["stable-ip", "split-dns"],
        ["domain-cert"],
        ["core", "monitoring"] + (["ntfy-started", "ntfy-initialized"] if ntfy else []) + ["kuma-connected", "wud-started", "beszel-started", "homepage-started"],
        ["vault-account", "vault-signups-closed", "vault-connected"] + (["telegram-connected"] if telegram else [])
        + (["ntfy-ready"] if ntfy else []) + ["wud-connected", "kuma-channels"],
        ["backup-ready", "first-backup", "backup-timer", "watch-timer"],
        ["core-complete"],
    ]


def restored_phases(channel: str) -> list[str]:
    """The steps a restore on a new device finishes with the data of the backup (scripts/restore.sh). The host checks write their own timer."""
    return [phase for step in step_phases(channel) for phase in step if phase not in ("watch-timer", "core-complete")]


def phase_state(phase: str, *, exists, done) -> str:
    if done(phase):
        return "DONE"
    return "STALE" if exists(phase) else "PENDING"


def step_state(states: list[str]) -> str:
    if all(state == "DONE" for state in states):
        return "DONE"
    if any(state == "STALE" for state in states):
        return "STALE"
    if any(state == "DONE" for state in states):
        return "IN PROGRESS"
    return "PENDING"


def summary(channel: str, *, exists, done) -> list[tuple[int, str, str]]:
    rows = []
    for number, (name, phases) in enumerate(zip(STEP_NAMES, step_phases(channel)), 1):
        rows.append((number, name, step_state([phase_state(p, exists=exists, done=done) for p in phases])))
    return rows


def render(rows) -> list[str]:
    """One line for every step: a mark when it is done, an arrow where the installation goes on, a word when that is not enough."""
    from terminal_format import color, display_width, symbol
    marks = {kind: symbol(kind) for kind in ('success', 'warning', 'next')}
    wide = max(display_width(mark) for mark in marks.values())
    going_on = next((number for number, _, state in rows if state != "DONE"), None)
    longest = max(len(name) for _, name, _ in rows)
    lines = []
    for number, name, state in rows:
        kind = 'success' if state == 'DONE' else 'warning' if state == 'STALE' else 'next' if number == going_on else ''
        note = {'STALE': 'the settings changed, it runs again', 'IN PROGRESS': 'started'}.get(state, '')
        if kind == 'next' and not note:
            note = 'next'
        mark = marks.get(kind, '')
        shown = color(mark, {'success': 'green', 'warning': 'yellow'}[kind]) if kind in ('success', 'warning') else mark
        lines.append(f"  {shown}{' ' * (wide - display_width(mark))} {number:>2}  {name:<{longest}}  {note}".rstrip())
    return lines


def finished_text(rows) -> tuple[str, str]:
    """(sentence, command) below the steps; no command when all of them are done."""
    finished = sum(1 for _, _, state in rows if state == "DONE")
    if finished == len(rows):
        return f"All {len(rows)} steps are done.", ""
    return f"{finished} of {len(rows)} steps are done. Continue with:", "bash install.sh continue"


def server_rows(config) -> list[tuple[str, str]]:
    """The server in a few words, below the steps."""
    import socket
    import subprocess

    import docker_access

    def answer(*command):
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.stdout.strip() if result.returncode == 0 else None
    docker = answer('docker', 'info', '--format', '{{.ServerVersion}}')
    return [('Name', socket.gethostname()), ('Address', config['network']['host_ip']),
            ('Tailscale', answer('tailscale', 'ip', '-4') or 'not connected'),
            ('Docker', 'works without sudo' if docker is not None else
             'works after you connect over SSH again' if docker_access.session_is_older() else 'does not answer')]


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "restored":
        sys.stdout.write("\n".join(restored_phases(sys.argv[2])) + "\n")
        return 0
    from phase_state import STATUS, is_done, path_for
    from setup_config import load
    from terminal_format import blank_line, columns, command_block, heading, output as print
    try:
        config = load()
    except FileNotFoundError:
        print("  The installation has not started yet. Start it with:")
        blank_line()
        command_block("bash install.sh")
        return 0

    def exists(phase: str) -> bool:
        path = path_for(phase)
        return STATUS.is_dir() and path.is_file() and not path.is_symlink()

    rows = summary(config.get("notifications", {}).get("channel", "ntfy"), exists=exists, done=is_done)
    heading("INSTALLATION")
    for line in render(rows):
        print(line)
    blank_line()
    sentence, command = finished_text(rows)
    print("  " + sentence)
    if command:
        blank_line()
        command_block(command)
    heading("SERVER")
    columns(server_rows(config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
