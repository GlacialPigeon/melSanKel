"""Nginx Proxy Manager: the HTTPS certificate and the proxy hosts."""
import contextlib, datetime, json, secrets, subprocess, sys, time
import urllib.error, urllib.request
from datetime import timezone
from terminal_format import blank_line, columns, format_time, status as _status
from terminal_format import output as print, command_block as _commands
import catalogue
import certificates
from catalogue import read_env
import default_site
import devices
import interaction
import plugins
import shared_domain
from interaction import ask
import cli.registry as registry
import cli.base as base

def valid_certificate(cert):
    if cert.get('provider')!=certificates.way().NPM_PROVIDER or base.WILDCARD not in cert.get('domain_names',[]):return False
    expiry=cert.get('expires_on')
    if not expiry:return False
    try:
        when=datetime.datetime.fromisoformat(expiry.replace('Z','+00:00'))
        if when.tzinfo is None:when=when.replace(tzinfo=timezone.utc)
        return when>datetime.datetime.now(timezone.utc)
    except ValueError:return False

def existing_wildcard(client):
    return next((x for x in client.request('/nginx/certificates') if valid_certificate(x)),None)

def certificate_end(client):
    """(when it expires, days left) of the certificate in the proxy, or None."""
    cert=existing_wildcard(client)
    if not cert:return None
    expiry=datetime.datetime.fromisoformat(cert['expires_on'].replace('Z','+00:00'))
    if expiry.tzinfo is None:expiry=expiry.replace(tzinfo=timezone.utc)
    return expiry,(expiry-datetime.datetime.now(timezone.utc)).days

def cert_check(quiet=False):
    """True while the certificate is valid. `quiet`: nothing is said about one that is all right (a continued installation)."""
    try:
        client=Npm();client.authenticate(timeout=12)
        found=certificate_end(client)
        if not found or found[1]<0:
            _status('','There is no valid certificate for '+base.WILDCARD+'. Get one with:','error');blank_line();_commands('bash install.sh continue')
            return False
        expiry,days=found
        if days>=30 and quiet:return True
        when=format_time(expiry)
        if days<30:
            _status('','The certificate ends soon and was not renewed yet. See why:','warning')
            blank_line();_commands('mlsk logs nginx-proxy-manager')
        else:_status('','The certificate is valid, it renews by itself','success')
        blank_line()
        columns([('For',base.WILDCARD),('Until',when+(f' (in {days} days)' if days>1 else ' (in 1 day)' if days==1 else ' (today)' if days==0 else ''))])
        return True
    except interaction.Paused:
        interaction.paused();sys.exit(3)
    except (OSError,ValueError,RuntimeError,KeyError,urllib.error.URLError):
        _status('','The certificate could not be checked, Nginx Proxy Manager does not answer. Look at:','warning');blank_line();_commands('mlsk doctor')
        return False

def certificate_ready(client):
    """Say so when the certificate is there already. NPM can also finish after our request has timed out."""
    if not existing_wildcard(client):return False
    _status('',f'Certificate for {base.WILDCARD} is ready','success')
    return True

def choose(*choices):
    """The number of the choice. One more answer is added at the end, which pauses."""
    options=[*choices,interaction.leave()]
    print('\n'+''.join(f'  [{number}] {text}\n' for number,text in enumerate(options,1)))
    selected=int(interaction.choice(tuple(str(number) for number in range(1,len(options)+1))))
    if selected==len(options):raise interaction.Paused()
    print()
    return selected

# The tunnel always comes with https, so `ssl_forced` cannot see that the visitor used http://. Cloudflare says so
# in CF-Visitor. X-Forwarded-Proto is not used: through a tunnel it is not reliable, and a wrong one would never stop redirecting.
TO_HTTPS="""if ($http_cf_visitor ~ '"scheme":"http"') { return 301 https://$host$request_uri; }"""

def choose_some(*options):
    """The numbers of one or more choices; the last answer pauses and stands alone."""
    options=[*options,interaction.leave()];last=str(len(options))
    print('\n'+''.join(f'  [{number}] {text}\n' for number,text in enumerate(options,1)))
    selected=interaction.choices([str(number) for number in range(1,len(options)+1)],alone=(last,))
    if last in selected:raise interaction.Paused()
    print()
    return [int(number) for number in selected]

def domain_cert():
    """Step 5: the domain leads to this server and has a certificate (src/certificate_ways/)."""
    client=Npm();client.authenticate()
    certificates.way().step(client)

def renew_certificate():
    """A certificate that Nginx Proxy Manager cannot renew itself is renewed here, before it ends. Quiet: `mlsk watch` warns."""
    renew=getattr(certificates.way(),'renew',None)
    if not renew:return
    try:renew()
    except (OSError,RuntimeError,ValueError,KeyError,subprocess.SubprocessError) as error:base._operations_log('The certificate was not renewed: '+str(error))

def upload_certificate(client,name,certificate,key):
    """Puts a certificate of our own into the proxy; the one that is there already gets the new content, so every address keeps it."""
    found=next((c for c in client.request('/nginx/certificates') if c.get('provider')=='other' and name in c.get('domain_names',[])),None)
    number=(found or client.request('/nginx/certificates',{'provider':'other','nice_name':name}))['id']
    border='melsankel'+secrets.token_hex(12)
    body=''.join(f'--{border}\r\nContent-Disposition: form-data; name="{field}"; filename="{field}.pem"\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n{text}\r\n' for field,text in (('certificate',certificate),('certificate_key',key)))
    client.request(f'/nginx/certificates/{number}/upload',(body+f'--{border}--\r\n').encode(),content_type='multipart/form-data; boundary='+border)
    if found:_nginx('-s','reload')  # nginx reads the files only when it starts

def _api_message(error):
    """What NPM says about a refused request: its error message only, never the request, shortened."""
    try:
        message=str(json.load(error).get('error',{}).get('message',''))
    except (OSError,ValueError,AttributeError):
        return ''
    return message.strip()[:20000]

class NpmLoginRequired(RuntimeError):
    pass

class NpmTwoStep(RuntimeError):
    """The administrator turned on the two-step login. A program cannot type the code of a phone, so waiting changes nothing."""
    commands=('mlsk repair proxy',)
    def __init__(self):
        super().__init__('Nginx Proxy Manager asks for a code at login, so melSanKel cannot add addresses. Turn it off there: your name, Two-Factor Auth. Then:')

class Npm:
    def __init__(self):
        e=read_env(base.ROOT/'nginx-proxy-manager/.env');self.base=f'http://127.0.0.1:{e["HOST_PORT"]}/api';self.token=''
        self.login={'identity':e['INITIAL_ADMIN_EMAIL'],'secret':e['INITIAL_ADMIN_PASSWORD']}
    def request(self,path,data=None,method=None,content_type=None,timeout=40):
        headers={}
        if self.token:headers['Authorization']='Bearer '+self.token
        if data is not None:
            if not isinstance(data,bytes):data=json.dumps(data).encode();content_type='application/json'
            headers['Content-Type']=content_type
        req=urllib.request.Request(self.base+path,data=data,headers=headers,method=method)
        try:
            with urllib.request.urlopen(req,timeout=timeout) as r:return json.load(r)
        except urllib.error.HTTPError as ex:
            # Never echo an API response that could contain private credentials.
            if path=='/tokens' and ex.code in (400,401,403):
                raise NpmLoginRequired('NPM administrator credentials need to be updated.') from None
            error=RuntimeError('NPM API '+path+' HTTP '+str(ex.code))
            error.detail=_api_message(ex)
            raise error from None
    def authenticate(self,timeout=240,quiet=False):
        deadline=time.monotonic()+timeout
        changed=False
        while True:
            try:
                answer=self.request('/tokens',self.login)
                if answer.get('requires_2fa'):raise NpmTwoStep
                self.token=answer['token']
                if changed:base.env_update('nginx-proxy-manager',{'INITIAL_ADMIN_EMAIL':self.login['identity'],'INITIAL_ADMIN_PASSWORD':self.login['secret']})
                return
            except NpmTwoStep:raise
            except NpmLoginRequired:
                if not sys.stdin.isatty():
                    raise RuntimeError('NPM login needs attention. Update it in an interactive SSH terminal.') from None
                print('  Sign in using the current Nginx Proxy Manager administrator account.')
                email=ask('NPM administrator email')
                password=ask('NPM administrator password',secret=True,strip=False)
                self.login={'identity':email,'secret':password};changed=True
                deadline=time.monotonic()+timeout
            except (OSError,ValueError,RuntimeError,KeyError):
                if time.monotonic()>deadline:
                    if not quiet:
                        print('  NPM is unreachable. Check its service, then run:')
                        _commands('mlsk repair proxy')
                    raise RuntimeError('NPM could not be reached.') from None
                time.sleep(3)

def _nginx(*arguments):
    """Run nginx inside NPM without printing; its output appears only when it fails."""
    try:
        base.compose('nginx-proxy-manager','exec','-T','app','nginx',*arguments,capture_output=True,text=True)
    except subprocess.CalledProcessError as failure:
        detail=((failure.stderr or '')+(failure.stdout or '')).strip()
        raise RuntimeError('The nginx check of Nginx Proxy Manager failed:\n'+detail) from None

def unknown_addresses(client,certificate_id):
    """Unknown names answer with a real 404 (24.8). A cosmetic page never stops an installation (N1).

    A failure is written to the operations log only; the next `mlsk repair proxy` tries again and
    `mlsk doctor` and `mlsk selftest` show whether it worked.
    """
    try:
        _,errors=default_site.ensure(client.request,certificate_id,base.WILDCARD)
    except Exception as error:  # nothing here may end the installation
        errors=['unexpected '+error.__class__.__name__]
    for error in errors:
        base._operations_log('NPM: the answer for unknown addresses was not set ('+error+'). Run: mlsk repair proxy')
    return not errors

def app_registry_project(slug):
    import app_registry
    return app_registry.project_name(slug)

def _domain_token(certificate_id):
    """The token of the domain provider, where Nginx Proxy Manager keeps it for the next certificate. It is never shown or saved.

    Until August 2026 it kept it in a file too, now only in its database (129). That one is read into the memory of this command."""
    def read(path):
        found=base.run(['docker','exec','mlsk-nginx-proxy-manager','cat',path],capture_output=True,check=False)
        return found.stdout if not found.returncode else b''
    number=int(certificate_id)
    text=read(f'/etc/letsencrypt/credentials/credentials-{number}').decode(errors='replace')
    data=b'' if text else read('/data/database.sqlite')
    if data:
        import sqlite3
        with contextlib.suppress(sqlite3.Error,ValueError,TypeError,AttributeError),contextlib.closing(sqlite3.connect(':memory:')) as database:
            database.deserialize(data)
            row=database.execute('SELECT meta FROM certificate WHERE id=? AND is_deleted=0',(number,)).fetchone()
            text=json.loads(row[0]).get('dns_provider_credentials') or ''
    return text.partition('=')[2].strip()

def follow_names(certificate_id=None,force=False):
    """In a domain that is in use, every service, application and device has a record of its own, and Pi-hole answers only for them.
    `force`: look at the records of every domain, also of one that is only for this server (`mlsk repair proxy`, and after a restore: somebody
    may have deleted them, 127). Returns whether they were looked at and are right."""
    if not catalogue.IN_USE and not force:return False
    provider=plugins.get('providers',catalogue.PROVIDER)
    if not hasattr(provider,'set_address'):return False  # no domain, or one of the own network
    def token():
        number=certificate_id
        if number is None:
            client=Npm();client.authenticate();found=existing_wildcard(client);number=found and found['id']
        return _domain_token(number) if number else ''
    way=plugins.get('access_ways','cloudflare')
    opened=way.targets() if (base.ROOT/way.SERVICE/'.env').is_file() else {}
    if not catalogue.IN_USE:
        note=_whole_domain(provider,token(),opened)
        if note:_status('',note+'\nTry it again with: mlsk repair proxy','warning')
        return not note
    hosts=[host for host in shared_domain.names(base.apps(),[devices.hostname(d,base.DOMAIN) for d in devices.read(base.ROOT)]) if host.endswith('.'+base.DOMAIN)]
    good,note=shared_domain.follow(base.ROOT,hosts,token,provider,base.DOMAIN,base.HOST,opened,force)
    wanted=shared_domain.line(good,base.HOST)
    if base.read_env(base.ROOT/'pihole/.env').get(shared_domain.SETTING)!=wanted:
        base.env_update('pihole',{shared_domain.SETTING:wanted})
        base.task(base.compose_command('pihole','up','-d','--wait','--wait-timeout','180','--pull','never'),'Telling Pi-hole the names','Pi-hole knows the names of all services')
    if note:_status('',note+'\nTry it again with: mlsk repair proxy','warning')
    return force and not note

def _whole_domain(provider,token,opened):
    """The records of a domain that is only for this server, and those of the services that are open from outside. '' or what is wrong."""
    if not token:return f'The records of {base.DOMAIN} could not be checked at {provider.LABEL}, because its token was not found'
    problem=provider.set_address(base.DOMAIN,base.HOST,token)
    if problem or not opened or not hasattr(provider,'follow_names'):return problem
    foreign,problem=provider.follow_names(base.DOMAIN,base.HOST,token,list(opened),[],opened)
    return problem or ' '.join(provider.foreign_record(name) for name in foreign)

def proxy_sync(announce=False):
    """Create the missing HTTPS proxy hosts. Silent unless `announce` (the explicit commands)."""
    client=Npm();client.authenticate()
    certificate=existing_wildcard(client)
    if not certificate:
        base.abort('Complete the certificate setup:','bash install.sh continue')
    cid=certificate['id']
    proxies=client.request('/nginx/proxy-hosts');routes=[]
    live=set(base.run(['docker','ps','--format','{{.Names}}'],capture_output=True,text=True).stdout.splitlines())
    for a in base.apps():
        if a['port'] and ('mlsk-'+a['slug']+('' if a['main']=='app' else '-'+a['main'])) in live:
            target=base.HOST if a.get('hostnet') else a['slug']
            routes.append((a['hostname'],a['internal_port'],a['scheme'],a['slug'],target))
        for host,port,scheme,_ in a['routes']:
            if 'mlsk-'+a['slug'] not in live:continue
            if host=='cryptpad-sandbox.'+base.DOMAIN:target,internal='cryptpad',3001
            elif host=='bar-api.'+base.DOMAIN:target,internal='bar-assistant-api',8080
            elif host=='bar-search.'+base.DOMAIN:target,internal='bar-assistant-search',7700
            else:target,internal=base.HOST,port
            routes.append((host,internal,scheme,a['slug'],target))
    # User apps reuse this exact NPM client, wildcard certificate and proxy
    # creation path. Only running Compose services attached to mlsk_lab qualify.
    for user in base.apps():
        if user.get('always', False) or user.get('deployment') != 'deployed':
            continue
        if not user.get('integrations', {}).get('npm', False):
            continue
        if not user.get('hostname') or not user.get('internal_port') or not user.get('main'):
            continue
        containers = base.run(
            ['docker', 'ps', '-q', '--filter',
             'label=com.docker.compose.project='+app_registry_project(user['slug']),
             '--filter', 'label=com.docker.compose.service='+user['main']],
            capture_output=True, text=True).stdout.split()
        if len(containers) != 1:
            continue
        detail = json.loads(base.run(
            ['docker', 'inspect', '--format', '{{json .}}', containers[0]],
            capture_output=True, text=True).stdout)
        if 'mlsk_lab' not in (detail.get('NetworkSettings', {}).get('Networks') or {}):
            continue
        target = detail['Name'].lstrip('/')
        routes.append((user['hostname'], user['internal_port'], user['scheme'],
                       user['slug'], target))
    # A NAS or a printer of the person: nothing runs here, its own address is the target.
    routes+=[(devices.hostname(d,base.DOMAIN),d['port'],d['scheme'],d['slug'],d['host']) for d in devices.read(base.ROOT)]
    failures=[];hsts={service.ID for service in plugins.load('services') if getattr(service,'HSTS',False)}
    for host,port,scheme,slug,target in routes:
        found=next((p for p in proxies if host in p.get('domain_names',[])),None)
        if found:continue  # Don't overwrite custom user overrides.
        # N9: without these nginx limits an upload to 1 MB (Vaultwarden attachments) and ends a connection after 60 s.
        # A visitor through the tunnel comes from the container of it; Cloudflare says who it really is, and nobody else may (P7).
        extra=f'set_real_ip_from {catalogue.PROXY_CIDR};\nreal_ip_header CF-Connecting-IP;\n'
        extra+='client_max_body_size 0;\nproxy_read_timeout 600s;\nproxy_send_timeout 600s;\n'
        extra+=default_site.unavailable_config()+TO_HTTPS
        data={'domain_names':[host],'forward_scheme':scheme,'forward_host':target,
              'forward_port':int(port),'certificate_id':cid,'ssl_forced':True,
              'hsts_enabled':slug in hsts,'hsts_subdomains':False,'http2_support':True,
              # N10: block_exploits stays off; on a private network it adds little and can refuse WebDAV-style requests.
              'allow_websocket_upgrade':True,'block_exploits':False,
              'caching_enabled':False,'access_list_id':0,'advanced_config':extra,
              'locations':[],'meta':{}}
        try:
            result=client.request('/nginx/proxy-hosts',data)
            if result.get('meta',{}).get('nginx_online') is False:failures.append(host)
        except RuntimeError:failures.append(host)
    if failures:base.abort('Check NPM proxies: '+', '.join(failures),'mlsk repair proxy')
    follow_names(cid,announce)
    unknown_addresses(client,cid)
    _nginx('-t')
    _nginx('-s','reload')
    if announce:
        _status('',f'HTTPS is set up for {len(routes)} addresses (certificate {base.WILDCARD})','success')

def _cert_check_args(q):
    q.add_argument('--quiet', action='store_true', help='print only what needs attention')

@registry.command('cert-check', setup=_cert_check_args, rows=[('ADVANCED', 940, 'mlsk cert-check', 'Show until when the HTTPS certificate is valid')])
def _run_cert_check(a):
    sys.exit(0 if cert_check(a.quiet) else 1)

@registry.command('domain-cert', internal=True)
def _run_domain_cert(a):
    try:domain_cert()
    except KeyboardInterrupt:raise interaction.Paused() from None
