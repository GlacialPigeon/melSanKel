"""/cert: days until the certificate expires."""

ID = 'cert'
DESCRIPTION = 'How long the certificate is good for'
KIND = 'read'
ORDER = 70


def run(bot, chat_id, argument):
    days = bot.system.status().get('certificate_days')
    return 'The certificate cannot be read.' if days is None else f"The certificate is good for {days} more day{'' if days == 1 else 's'}. It renews by itself."
