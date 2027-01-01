#!/usr/bin/env python3
"""`bash install.sh report` / `mlsk report`: one diagnostic file to share (38.2).

Writes `melsankel-report-<date>.txt` (0600) in the clone with:
  header        commit, OS, hardware, disks, versions, images with digests
  timeline      every step: ID, start, duration, result
  failed steps  the full output; successful steps keep their last 40 lines
                (`--full` adds all raw output)
  state         installation steps, doctor, containers, Tailscale
  selftest      the result of `mlsk selftest` (nothing is sent)
  configuration without secrets

Secrets (passwords, tokens, keys, login URLs) are always replaced with
<redacted>. Identifiers (domain, LAN IP, e-mail) stay visible, because the
report is local and meant for debugging; `--redact-identifiers` replaces them
with <DOMAIN>, <LAN_IP> and <EMAIL>.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import events
import redact
import unexpected

SUCCESS_TAIL = 40
FOOTER = 'Secrets were redacted; identifiers are visible. Review before sharing.'
FOOTER_IDENTIFIERS = 'Secrets and identifiers were redacted. Review before sharing.'


def run(args, timeout=30, env=None):
    """Output of a command, or a short note why there is none."""
    try:
        result = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=timeout, env=env)
    except FileNotFoundError:
        return f'(not available: {args[0]} is not installed)'
    except subprocess.TimeoutExpired:
        return f'(not available: {args[0]} did not answer in {timeout} s)'
    except OSError as exc:
        return f'(not available: {exc.__class__.__name__})'
    text = (result.stdout + result.stderr).strip()
    if result.returncode != 0:
        return f'(exit code {result.returncode})\n{text}'.strip()
    return text or '(no output)'


def _read(path):
    if not path:
        return ''
    try:
        return Path(path).read_text(errors='replace').strip()
    except OSError:
        return ''


def _config():
    """The saved configuration, or None before the wizard has run."""
    try:
        from setup_config import config_path, load
        path = config_path()
        return load(allow_stale=True), path
    except Exception:
        return None, None


def header(root):
    lines = []
    commit = run(['git', '-C', root, 'rev-parse', '--short', 'HEAD'])
    branch = run(['git', '-C', root, 'rev-parse', '--abbrev-ref', 'HEAD'])
    lines.append(f'Commit:       {commit} ({branch})')
    os_name = ''
    for line in _read('/etc/os-release').splitlines():
        if line.startswith('PRETTY_NAME='):
            os_name = line.split('=', 1)[1].strip('"')
    lines.append(f'OS:           {os_name or platform.platform()}')
    lines.append(f'Architecture: {platform.machine()}')
    model = _read('/proc/device-tree/model').replace('\x00', '')
    if model:
        lines.append(f'Model:        {model}')
    memory = next((line for line in _read('/proc/meminfo').splitlines() if line.startswith('MemTotal')), '')
    lines.append(f'Memory:       {memory.split(":", 1)[-1].strip() or "unknown"}')
    lines.append('Disks:')
    lines.extend('  ' + line for line in run(['df', '-h', '-x', 'tmpfs', '-x', 'devtmpfs', '-x', 'overlay']).splitlines())
    lines.append(f'Docker:       {run(["docker", "--version"])}')
    lines.append(f'Compose:      {run(["docker", "compose", "version"])}')
    tailscale = run(['tailscale', 'version']).splitlines()
    lines.append(f'Tailscale:    {tailscale[0] if tailscale else "unknown"}')
    lines.append(f'Bitwarden CLI: {bitwarden_version()}')
    lines.append('Images (with digests):')
    lines.extend('  ' + line for line in run(['docker', 'images', '--digests', '--format',
                                                '{{.Repository}}:{{.Tag}} {{.Digest}}']).splitlines())
    return '\n'.join(lines)


def bitwarden_version():
    """`bw --version` without creating the user's Bitwarden data folder (a report changes nothing)."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix='melsankel-bw-') as scratch:
        env = {**os.environ, 'BITWARDENCLI_APPDATA_DIR': scratch}
        lines = [line for line in run(['bw', '--version'], env=env).splitlines()
                 if not line.startswith('Could not find')]
    return '\n'.join(lines) or '(no output)'


def timeline(root):
    items = events.read_events(root)
    steps = [item for item in items if item.get('kind', 'step') == 'step']
    if not steps:
        return '(no steps are recorded yet)'
    lines = [f'{"ID":4} {"Started (UTC)":20} {"Duration":>9}  {"Result":8} Label']
    for item in steps:
        lines.append(f'{item.get("id", "?"):4} {str(item.get("started", ""))[:19]:20} '
                     f'{item.get("duration_s", 0):>8.1f}s  {item.get("result", "?"):8} {item.get("label", "")}')
    phases = [item for item in items if item.get('kind') == 'phase']
    if phases:
        lines.append('')
        lines.append('Step durations:')
        for item in phases:
            lines.append(f'  {item.get("phase", "?"):28} {item.get("duration_s", 0):>8.1f}s')
    failures = [item for item in items if item.get('kind') == 'notify']
    if failures:
        lines.append('')
        lines.append(f'Notification failures: {len(failures)} (channels: '
                     + ', '.join(sorted({str(item.get("channel")) for item in failures})) + ')')
    return '\n'.join(lines)


def step_outputs(root, full=False):
    steps = [item for item in events.read_events(root) if item.get('kind', 'step') == 'step']
    if not steps:
        return '(no step output is recorded yet)'
    blocks = []
    for item in steps:
        output = events.step_output(root, item['id'])
        failed = item.get('result') != 'OK'
        if not failed and not full:
            output = output[-SUCCESS_TAIL:]
        title = f'== {item["id"]} {item.get("label", "")} [{item.get("result", "?")}, exit {item.get("exit_code", "?")}] =='
        scope = '' if failed or full or len(output) < SUCCESS_TAIL else f'(last {SUCCESS_TAIL} lines)\n'
        blocks.append(title + '\n' + scope + ('\n'.join(output) if output else '(no output)'))
    return '\n\n'.join(blocks)


def state(root):
    parts = []
    parts.append('Installation steps:\n' + _indent(run(['python3', str(Path(root) / 'src/phase_state.py'), 'status'])))
    parts.append('mlsk doctor:\n' + _indent(run(['mlsk', 'doctor', '--all'], timeout=60) if _has('mlsk') else '(not installed yet)'))
    parts.append('mlsk watch:\n' + _indent(run(['mlsk', 'watch', '--all'], timeout=120) if _has('mlsk') else '(not installed yet)'))
    parts.append('Containers:\n' + _indent(run(['docker', 'ps', '-a', '--format',
                                                '{{.Names}}\t{{.Status}}\t{{.Image}}'])))
    parts.append('Tailscale:\n' + _indent(tailscale_summary()))
    return '\n\n'.join(parts)


def _has(program):
    from shutil import which
    return which(program) is not None


def _indent(text):
    return '\n'.join('  ' + line for line in text.splitlines()) or '  (none)'


def tailscale_summary():
    out = run(['tailscale', 'status', '--json'])
    try:
        status = json.loads(out)
    except ValueError:
        return out
    me = status.get('Self') or {}
    return '\n'.join([
        f'Backend:        {status.get("BackendState")}',
        f'Approved routes: {", ".join(me.get("PrimaryRoutes") or []) or "none"}',
        f'Key expiry:     {me.get("KeyExpiry") or "disabled"}',
        f'DNS:            {", ".join((status.get("CurrentTailnet") or {}).get("MagicDNSSuffix", "").split()) or "n/a"}',
    ])


def selftest_text():
    try:
        import selftest
        results = selftest.run_checks(selftest.Context.live(), notify=False)
    except Exception as exc:  # before installation there is nothing to test yet
        return f'(not available yet: {exc.__class__.__name__})'
    return selftest.render_plain(results)


def build(root, *, full=False, identifiers=False):
    """The complete report text, redacted."""
    config, config_file = _config()
    sections = [
        ('melSanKel diagnostic report', f'Created: {datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}'),
        ('Environment', header(root)),
        ('Timeline of steps', timeline(root)),
        ('Step output', step_outputs(root, full=full)),
        ('State', state(root)),
        ('Unexpected errors', unexpected.saved(((config or {}).get('paths') or {}).get('stacks_dir', '/opt/stacks')) or '(none)'),
        ('Selftest', selftest_text()),
        ('Configuration (no secrets)', _read(config_file) or '(no configuration saved yet)'),
    ]
    body = []
    for title, text in sections:
        body.append(title + '\n' + '-' * len(title) + '\n' + text)
    body.append(FOOTER_IDENTIFIERS if identifiers else FOOTER)
    text = '\n\n'.join(body) + '\n'
    known = None
    if identifiers and config:
        known = {'domain': (config.get('domain') or {}).get('name'),
                 'lan_ip': (config.get('network') or {}).get('host_ip'),
                 'email': (config.get('domain') or {}).get('email')}
    return redact.redact(text, identifiers=known)


def write(root, text, *, when=None):
    """Save the report next to the install logs, readable by the owner only."""
    when = when or datetime.datetime.now()
    path = Path(root) / f'melsankel-report-{when:%Y-%m-%d-%H%M}.txt'
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0)
    old = os.umask(0o077)
    try:
        fd = os.open(path, flags, 0o600)
    finally:
        os.umask(old)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(text)
    path.chmod(0o600)
    return path


def main(argv=None):
    from terminal_format import blank_line, command_block, literal, output, status
    parser = argparse.ArgumentParser(prog='report', description='Save a diagnostic report to share.')
    parser.add_argument('--full', action='store_true', help='include all raw output of every step')
    parser.add_argument('--redact-identifiers', action='store_true',
                        help='also replace the domain, LAN IP and e-mail address')
    args = parser.parse_args(argv)
    root = events.clone_root()
    if root is None:
        status('', 'The melSanKel folder could not be found. Run the command from it.', 'error', file=sys.stderr)
        return 1
    path = write(root, build(root, full=args.full, identifiers=args.redact_identifiers))
    status('', 'The report is saved:', 'success')
    blank_line()
    literal(str(path), indent='    ', style='cyan')
    blank_line()
    if args.redact_identifiers:
        output('  Passwords, tokens, your domain, address and email are taken out. Read it before you share it.')
        return 0
    output('  Passwords and tokens are taken out. Your domain, address and email are still in it. Without them:')
    blank_line()
    command_block('mlsk report --redact-identifiers')
    return 0


if __name__ == '__main__':
    sys.exit(main())
