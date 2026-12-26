"""P8, the part of melSanKel: src/mail_relay.py against the real Postfix, and the .env and compose.yaml that melSanKel writes for Mailpit.
Started by p8_mail.sh: p8_mail.py try, or p8_mail.py write FOLDER."""
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import catalogue
import mail_relay
from _sample_config import sample_config

USER, PASSWORD, SENDER = 'sender@example.com', 'only-for-this-test', 'noreply@example.com'
if sys.argv[1] == 'try':
    for name, server, port, password, sender in (('right', 'localhost', 5587, PASSWORD, SENDER), ('password', 'localhost', 5587, 'wrong', SENDER),
                                                 ('sender', 'localhost', 5587, PASSWORD, 'noreply@other.example'), ('server', 'localhost', 5999, PASSWORD, SENDER),
                                                 ('certificate', '127.0.0.1', 5587, PASSWORD, SENDER), ('encryption', '127.0.0.1', 8026, PASSWORD, SENDER)):
        try:
            print('INFO ', name + ':', mail_relay.try_out(server, port, USER, password, sender, 'ana@example.org'))
        except mail_relay.Refused as refused:
            print('INFO ', name + ':', refused)
else:
    folder = Path(sys.argv[2])
    config = sample_config()
    config['system']['architecture'] = platform.machine()  # the sample is for ARM64
    config['images'] = {'mode': 'latest'}
    catalogue.render(folder, permissions=False, config=config)
    env = folder / 'mailpit/.env'
    values = catalogue.read_env(env)
    values.update(mail_relay.settings('p8-postfix', 587, USER, PASSWORD, 'plain', SENDER, ['ana@example.org', 'bor+x@example.org', "o'dd$1@example.org"]))
    os.remove(env)
    catalogue.write_env(env, values)
    print('INFO ', values['MP_SMTP_RELAY_MATCHING'])
