"""/net: the address of the server, its name and Tailscale."""
from bot_text import esc

ID = 'net'
DESCRIPTION = 'Address and domain of the server, Tailscale'
KIND = 'read'
ORDER = 140
STATES = {'NeedsLogin': 'signed out', 'Stopped': 'off', 'NeedsMachineAuth': 'waits for your approval'}


def run(bot, chat_id, argument):
    facts = bot.system.net()
    lines = ['<b>Network</b>']
    if facts.get('ip'):
        lines.append('Address: ' + esc(facts['ip']))
    if facts.get('domain'):
        lines.append('Domain: ' + esc(facts['domain']))
    if facts.get('tailscale'):
        lines.append('Tailscale: ' + esc(STATES.get(facts.get('tailscale'), facts['tailscale'].lower())) + (' (' + esc(', '.join(facts['tailscale_ips'])) + ')' if facts.get('tailscale_ips') else ''))
    return '\n'.join(lines)
