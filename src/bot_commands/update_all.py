"""/update_all: update every service that has only a patch update waiting (1.2.3 to 1.2.4). Minor and major updates and
new builds without a version are never included."""
from bot_text import Proposal, esc

ID = 'update_all'
DESCRIPTION = 'Update every service with a patch update (dangerous: asks twice)'
KIND = 'danger'
ORDER = 310


def patches(bot):
    """The rows of patch updates. What's Up Docker itself is left out: it needs its own careful update with /update."""
    return [row for row in bot.system.updates() if row['kind'] == 'patch' and not row.get('self')]


def run(bot, chat_id, argument):
    if not patches(bot):
        return 'There are no patch updates (1.2.3 to 1.2.4). Other updates go one by one with /update.'
    return bot.propose(chat_id, ID, '')


def confirm(bot, argument):
    rows = patches(bot)
    if not rows:
        return 'There are no patch updates.'
    listing = '\n'.join(f"{esc(row['app'])}: {esc(row['current'])} → {esc(row['new'])}" for row in rows)
    text = f'Update {len(rows)} service{"" if len(rows) == 1 else "s"} with a patch update?\n{listing}'
    return Proposal(text, second='⚠️ <b>Dangerous.</b> ' + text + '\nThey are updated one after the other and each is unreachable for a moment. '
                                   'A patch update can still break something.', second_label='I understand, update all')


def execute(bot, argument):
    rows = patches(bot)
    if not rows:
        return False, 'The updates are gone meanwhile, see /updates.'
    done, failed = [], []
    for row in rows:
        ok, _ = bot.system.run_update(row)
        (done if ok else failed).append(row['app'])
        if not ok:
            break  # the first failure stops the rest: one broken update is enough to look at
    text = f"{len(done)} of {len(rows)} updated"
    if failed:
        text += f". {failed[0]} failed, so the others were not touched"
    return not failed, text + '.'
