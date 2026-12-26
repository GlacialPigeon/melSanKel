"""/cancel_reboot: stop a restart or a shutdown that is waiting (the one minute after /reboot). One press, no question: time is short."""

ID = 'cancel_reboot'
DESCRIPTION = 'Cancel a restart that is waiting'
KIND = 'action'
ORDER = 305
NEEDS_IDLE = False


def run(bot, chat_id, argument):
    if argument.strip():
        return 'Send just /cancel_reboot.'
    return bot.system.cancel_reboot()[1]
