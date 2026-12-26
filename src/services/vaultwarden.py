"""Core service: Vaultwarden. One file describes the Compose project of this service."""
import catalogue as c
import vault_push

ID='vaultwarden'
LABEL='Vaultwarden'
ORDER=10
CHANGELOG='https://github.com/dani-garcia/vaultwarden/releases'
HOMEPAGE = ('Passwords & mail', 'vaultwarden', 'Passwords', 6)
EXPECTED_STATUS = (200,)
RESTART_ORDER = 4
STEP = 'core'
MAIL_SENDER = 'SMTP_FROM'
FROM_OUTSIDE = 'Turn on two-step login in Vaultwarden first: Settings > Security > Two-step login'
HOSTNAME='vault'  # first part of the address; the domain follows
TRASH_DAYS='30'  # what lies in the trash longer is deleted for good, the same as at Bitwarden; without it the trash is never emptied
# Vaultwarden copies its own database next to it (`data/db_DATE.sqlite3`). When that fails the update does not start; copies are kept 30 days.
COPY_DATABASE="/vaultwarden backup && { find /data -maxdepth 1 -name 'db_*.sqlite3' -mtime +30 -delete || true; }"


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    a=c.App('vaultwarden','Vaultwarden','Passwords','vaultwarden/server',80,['./data:/data'],{'DOMAIN':'https://vault.__MLSK_DOMAIN__','SIGNUPS_ALLOWED':'true','INVITATIONS_ALLOWED':'true','ADMIN_TOKEN':'','TRASH_AUTO_DELETE_DAYS':TRASH_DAYS,**vault_push.OFF},login='Create your first account manually. The admin page is off; turn it on with: mlsk vault admin enable. Existing Bitwarden is unchanged.',host='vault',source='https://github.com/dani-garcia/vaultwarden/wiki')
    a.quick_start()
    # Before an update, asked for by What's Up Docker: it can bring back the old program, not a database that the new one has changed.
    a.compose['services']['app']['labels'].update({'wud.hook.1.phase':'pre','wud.hook.1.type':'exec','wud.hook.1.command':COPY_DATABASE,'wud.hook.1.timeout':'120000'})
    a.smtp({'SMTP_HOST':'mailpit','SMTP_PORT':'1025','SMTP_SECURITY':'off','SMTP_FROM':c.EMAIL,'SMTP_FROM_NAME':'melSanKel'})
