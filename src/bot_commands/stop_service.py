"""/stop_service NAME: stop one service. Pi-hole and the proxy are dangerous to stop: they need the danger switch and a second press."""
from bot_text import DANGER_OFF, Proposal

ID = 'stop_service'
DESCRIPTION = 'Stop one service'
KIND = 'action'
ORDER = 260
TAKES_VALUE = True
QUESTION = 'Stop which service?'
DANGEROUS = {
    'pihole': 'Without Pi-hole no device in your network finds websites, and this chat may stop working too.',
    'nginx-proxy-manager': 'Without it none of your services can be opened.',
}


def run(bot, chat_id, argument):
    rows = bot.system.apps()
    if argument:
        return bot.choose_and_propose(chat_id, ID, QUESTION, [(row['slug'], row['name']) for row in rows], argument)
    running = [(row['slug'], row['name']) for row in rows if row['state'] != 'STOPPED']
    return bot.choose(chat_id, QUESTION, ID, running) if running else 'All services are stopped already.'


def confirm(bot, argument):
    row = next((row for row in bot.system.apps() if row['slug'] == argument), {'name': argument, 'state': ''})
    name = row['name']
    if row['state'] == 'STOPPED':
        return f'{bot.esc(name)} was stopped already.'
    if argument in DANGEROUS:
        if not bot.danger:
            return DANGER_OFF
        return Proposal(f'Stop <b>{bot.esc(name)}</b>?',
                        second=f'⚠️ <b>Dangerous.</b> Stop <b>{bot.esc(name)}</b>? {DANGEROUS[argument]} Start it again with /start_service.',
                        second_label='I understand, stop')
    return Proposal(f'Stop <b>{bot.esc(name)}</b>? It stays stopped until you start it.')


def execute(bot, argument):
    return bot.system.run_stop(argument)
