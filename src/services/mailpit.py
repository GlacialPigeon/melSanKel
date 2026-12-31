"""Core service: Mailpit. One file describes the Compose project of this service."""
import catalogue as c
import channels
import mail_relay

ID='mailpit'
LABEL='Mailpit'
ORDER=90
CHANGELOG='https://github.com/axllent/mailpit/releases'
HOMEPAGE = ('Passwords & mail', 'mailpit', 'Mail that stays on this server', 7)
RESTART_ORDER = 3
STEP = 'core'
PORTS = 'mail from your devices'
HOSTNAME='mailpit'  # first part of the address; `mail` is often the name of a real mail server


def logins(name, env, read, root):
    """The user and the password are one value: USER:PASSWORD."""
    user, separator, password = env.get('MP_UI_AUTH', '').partition(':')
    return [(name, (user, password))] if separator and user and password else []


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    mail={'MP_DATABASE':'/data/mailpit.db','MP_MAX_MESSAGES':'1000','MP_MAX_AGE':'720h','MP_SMTP_BIND_ADDR':'0.0.0.0:1025',
          # Some programs and devices cannot send without a username and a password: any will do, and none too.
          # The username becomes a tag of the message, so its sender can be found.
          'MP_SMTP_AUTH_ACCEPT_ANY':'true','MP_SMTP_AUTH_ALLOW_INSECURE':'true','MP_TAGS_USERNAME':'true','MP_SMTP_RELAY_ALL':'false','MP_UI_AUTH':'__MLSK_ADMIN__:'+c.password(),'MAILPIT_LOGIN_USER':'__MLSK_ADMIN__',**mail_relay.OFF}
    if channels.uses(c.CHANNEL,'ntfy') and c.ntfy_templates():mail['MP_WEBHOOK_URL']=c.mail_webhook(shared['ntfy_publisher_password'])
    a=c.App('mailpit','Mailpit','Local mail','axllent/mailpit',8025,['./data:/data'],mail,login='Web interface uses HTTP Basic Auth: __MLSK_ADMIN__ / password from MP_UI_AUTH in .env. Mail stays on this server; `mlsk mail on` sends it to the people on the list. A new message sends sender and subject (not the text) to ntfy, topic lab-info. Messages older than 30 days are deleted.',host=HOSTNAME,source='https://mailpit.axllent.org/docs/configuration/http/')
    # `mlsk mail devices on` puts port 1025 on the address of the server. Until then only the server itself reaches it, on any free port: a fixed
    # one could belong to another program, and Mailpit would not start.
    a.env['MAIL_SENDER']=''  # for `mlsk mail`, the services have it in their own settings
    a.env['SMTP_PUBLISH']='127.0.0.1::1025';a.compose['services']['app'].setdefault('ports',[]).append('${SMTP_PUBLISH}')
