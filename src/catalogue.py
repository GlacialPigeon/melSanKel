"""melSanKel core services. Generates Compose, never starts a service."""
from pathlib import Path
import json, secrets, re, os, string

import access
import core_images
import extras
import plugins
from setup_config import ADMIN, admin_email, load, validate

HOST = ROUTER = DOMAIN = EMAIL = ADMIN_EMAIL = TZ = USER = PROXY_CIDR = ""
USER_UID = USER_GID = 0
CONFIGURED = False
PLATFORM = 'linux/arm64'
CHANNEL = 'ntfy'
EXTRAS = {'services': extras.NONE}  # the optional services and their answers (extras.py)
ACCESS = []  # the chosen ways to reach the services from outside (src/access_ways/)
PROVIDER = 'duckdns'  # the domain provider plugin (src/providers/)
IN_USE = False  # the domain has a website or mail too (shared_domain.py)
TLS = 'production'  # 'staging' asks Let's Encrypt for a test certificate (no weekly limit, not trusted by browsers)
STACKS = '/opt/stacks'
# ntfy: one topic for what needs attention, one for information (20.3).
NTFY_TOPICS = ('lab-alerts', 'lab-info')
NTFY_USERS = ('publisher', 'reader')
# The inline message template that keeps the mail text out of ntfy needs ntfy 2.14 or newer. Older or
# unpinned images get no Mailpit webhook rather than one that could publish the whole message.
NTFY_TEMPLATE_MIN = (2, 14, 0)

def configure(cfg):
    """Set all runtime values from a validated, locally stored configuration."""
    global HOST, ROUTER, DOMAIN, EMAIL, ADMIN_EMAIL, TZ, USER, USER_UID, USER_GID, PROXY_CIDR, CONFIGURED, PLATFORM, CHANNEL, ACCESS, EXTRAS, STACKS, PROVIDER, TLS, IN_USE
    validate(cfg)
    HOST = cfg["network"]["host_ip"]
    ROUTER = cfg["network"]["gateway"]
    DOMAIN = cfg["domain"]["name"]
    EMAIL = "noreply@" + DOMAIN
    ADMIN_EMAIL = admin_email(cfg["domain"]["name"])
    TZ = cfg["system"]["timezone"]
    USER = cfg["system"]["username"]
    USER_UID = cfg["system"]["uid"]
    USER_GID = cfg["system"]["gid"]
    PROXY_CIDR = os.environ.get("MLSK_DOCKER_CIDR", "172.16.0.0/12")
    PLATFORM='linux/'+{'aarch64':'arm64','arm64':'arm64','x86_64':'amd64','amd64':'amd64'}[cfg['system']['architecture']]
    ACCESS=access.chosen(cfg)
    EXTRAS=extras.saved(cfg)
    CHANNEL=cfg.get('notifications',{}).get('channel','ntfy')
    PROVIDER=cfg['domain']['provider']
    IN_USE=bool(cfg['domain'].get('in_use'))
    TLS=cfg.get('tls',{}).get('mode','production')
    STACKS=cfg['paths']['stacks_dir']
    core_images.set_mode(cfg.get('images',{}).get('mode','verified'))
    CONFIGURED = True

def require_config():
    if not CONFIGURED:
        configure(load())

def _expand(value):
    """Expand only melSanKel placeholders, never arbitrary shell/env expressions."""
    if isinstance(value, str):
        for old, new in (
            ("__MLSK_DOMAIN__", DOMAIN),
            ("__MLSK_IP__", HOST),
            ("__MLSK_ADMIN__", ADMIN),
            ("__MLSK_MAIL_FROM__", EMAIL),
            ("__MLSK_LE_EMAIL__", ADMIN_EMAIL),
            ("__MLSK_PROXY_CIDR__", PROXY_CIDR),
        ):
            value = value.replace(old, new)
        return value
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_expand(v) for v in value)
    return value

try:
    configure(load())
except FileNotFoundError:
    pass

# W2: a weekly check (Monday 09:00); nothing is updated by the check. WUD itself stays on its own major version (44.3).
WUD_SCAN='0 9 * * 1'
WUD_OWN_TAGS=r'^9\.\d+\.\d+$$'
# The core services are the files in src/services/ (one file per service). Release notes (45.2) are fixed pages, never a guessed address.
try:
    _SERVICES=plugins.load('services');_SERVICES_ERROR=None
except plugins.PluginError as _error:  # an uninstall must still work; build() reports the problem
    _SERVICES=[];_SERVICES_ERROR=_error
CHANGELOGS={m.ID:m.CHANGELOG for m in _SERVICES}
ALWAYS={m.ID for m in _SERVICES}
# Beszel: the hub reaches the agent of this server through a Unix socket, so nothing new is published (B5).
FALLBACK_DNS='9.9.9.9'
BESZEL_SOCKET='/beszel_socket/beszel.sock'
def core_slugs():
    optional={m.ID for m in extras.modules()}-set(extras.chosen({'extras':EXTRAS}))
    return {m.ID for m in _SERVICES if m.ID not in optional and getattr(m,'enabled',lambda channel,outside:True)(CHANNEL,[way.ID for way in ACCESS])}
def category_id(group):
    return 'category-'+re.sub(r'[^a-z0-9]+','-',group.lower()).strip('-')
APPS=[]

def secret(n=32):
    """Internal application keys (n bytes), NOT user passwords."""
    return secrets.token_hex(n)

PASSWORD_SIGNS='-_.'  # signs that mean nothing in .env, in Compose, in USER:PASSWORD and in an address
TYPED='abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # without 0 O o 1 l I

def password(length=24):
    """A random password that is kept in Vaultwarden (B35). It starts with a letter, so no program takes it for an option."""
    alphabet=string.ascii_letters+string.digits+PASSWORD_SIGNS
    return secrets.choice(string.ascii_letters)+''.join(secrets.choice(alphabet) for _ in range(length-1))

def typed_password(length=12):
    """A random password that somebody enters on the screen of a printer (B35)."""
    return ''.join(secrets.choice(TYPED) for _ in range(length))
def ref(k):return '${'+k+'}'

def ntfy_templates():
    """True when ntfy can turn a JSON body into a title and message itself.

    The pinned version decides in both modes: the newest ntfy is never older than the pinned one, so in latest mode a
    pinned version that is new enough means the image is new enough too (no version number is guessed)."""
    tag=core_images.entry('ntfy/app')['tag']
    found=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)',tag)
    return bool(found) and tuple(int(n) for n in found.groups())>=NTFY_TEMPLATE_MIN

def mail_webhook(publisher_password):
    """Mailpit posts every new message here; ntfy publishes only the sender and the subject, never the text."""
    from urllib.parse import quote
    query='&'.join(k+'='+quote(v,safe='') for k,v in (
        ('template','yes'),('title','New mail'),('message','From {{.From.Address}}: {{.Subject}}'),
        ('priority','2'),('tags','email'),('click','https://mailpit.__MLSK_DOMAIN__')))
    return 'http://publisher:'+publisher_password+'@ntfy/lab-info?'+query
class App:
    def __init__(self,slug,name,group,image=None,port=None,mounts=None,env=None,uid=None,login='Create an account in the web interface on first launch.',path='/',scheme='http',hostnet=False,source='',host=None,use_dns=True):
        if uid is None:uid=USER_UID
        self.slug,self.name,self.group=slug,name,group
        self.index=len(APPS)+1
        self.port=18000+self.index if port else None
        self.internal=port
        self.hostname=(host or slug)+'.'+DOMAIN
        self.use_dns=use_dns
        self.url='https://'+self.hostname+path if port else ''
        self.path,self.scheme,self.hostnet=path,scheme,hostnet
        self.env={'TZ':TZ,'PUID':str(USER_UID),'PGID':str(USER_GID),'HOST_IP':HOST,'HOST_PORT':str(self.port or ''),'APP_DOMAIN':self.hostname,'APP_URL':self.url,'LOCAL_EMAIL':EMAIL,'RESTART_POLICY':'unless-stopped' if slug in ALWAYS else 'no'}
        self.compose={'name':'mlsk-'+slug,'services':{},'networks':{'default':{},'lab':{'external':True,'name':'mlsk_lab'}}}
        self.files={};self.dirs={};self.notes=[];self.login=login;self.source=source;self.extra_routes=[];self.needs_hardware=False
        if image:
            self.add('app',image,env=env,mounts=mounts,uid=uid)
            if port:self.web('app',port,hostnet=hostnet)
        APPS.append(self)
    def add(self,name,image,env=None,mounts=None,uid=None,net=True,**kw):
        if uid is None:uid=USER_UID
        # `image` is the repository; the pinned version and digest come from image_audit.json and are written literally.
        s={'image':core_images.ref(self.slug+'/'+name,image),'container_name':'mlsk-'+self.slug+('' if name=='app' else '-'+name),'platform':PLATFORM,'restart':ref('RESTART_POLICY'),'environment':{'TZ':ref('TZ')},'networks':{'default':{},'lab':{'aliases':[self.slug if name=='app' else self.slug+'-'+name]}} if net else {'default':{}},'logging':{'driver':'json-file','options':{'max-size':'10m','max-file':'3'}},'labels':{'io.melsankel.managed':'true','io.melsankel.app':self.slug,'wud.watch':'true','wud.watch.digest':'true'}}
        if self.slug in CHANGELOGS and name=='app':
            s['labels']['wud.display.name']=self.name;s['labels']['wud.link.changelog']=CHANGELOGS[self.slug]
        if env:
            for k,v in env.items():
                if isinstance(v,str) and '${' in v:s['environment'][k]=v
                else:self.env[k]=str(v);s['environment'][k]=ref(k)
        if mounts:
            s['volumes']=mounts
            for m in mounts:
                src=m.split(':')[0]
                if src.startswith('./') and not Path(src).suffix:self.dirs[src[2:]]=uid
        if net and self.use_dns:s['dns']=[HOST,FALLBACK_DNS]  # 26.4, K3: names still resolve while Pi-hole is down (only public ones)
        s.update(kw);self.compose['services'][name]=s
        return s
    def web(self,service,port,hostnet=False):
        s=self.compose['services'][service]
        if hostnet:
            self.port=port;self.env['HOST_PORT']=str(port)
            s.pop('networks',None);s['network_mode']='host'
        else:s.setdefault('expose',[]).append(str(port))
        self.internal=port
        self.main=service
    def quick_start(self):
        """Ready as soon as the service answers. The check of these images runs for the first time after 30 or 60 seconds, so
        every start waited that long. During a start period Docker checks every 5 seconds until the first good answer; the
        check itself and its later pace stay those of the image."""
        self.compose['services']['app']['healthcheck']={'start_period':'60s'}

    def smtp(self,mapping=None,service='app'):
        vals=mapping or {'SMTP_HOST':'mailpit','SMTP_PORT':'1025','SMTP_FROM':EMAIL}
        s=self.compose['services'][service]
        for k,v in vals.items():self.env[k]=str(v);s['environment'][k]=ref(k)
    def file(self,path,text,mode=0o640):self.files[path]=(text,mode)

def build():
    """Creates the App of every core service by calling the build function of each file in src/services/."""
    require_config()
    if _SERVICES_ERROR:raise _SERVICES_ERROR
    APPS.clear()
    shared={}
    for service in _SERVICES:service.build(shared)
    assert len(APPS)==len(_SERVICES),(len(APPS),len(_SERVICES))
    return APPS

def write_env(p,values,literal=False):
    # JSON-compatible double quotes; Compose escapes dollars with $$. Never source .env.
    # literal=True is for an `env_file` that holds JavaScript templates (WUD): single quotes, so that Compose
    # changes nothing (no `$` expansion, no `\\` escapes).
    if literal:
        for k,v in values.items():
            if "'" in str(v) or '\n' in str(v):raise ValueError('A literal value must not contain a single quote or a line break: '+k)
        text='\n'.join(k+"='"+str(v)+"'" for k,v in values.items())+'\n'
    else:
        text='\n'.join(k+'='+json.dumps(str(v).replace('$','$$'),ensure_ascii=False) for k,v in values.items())+'\n'
    if not p.exists():p.write_text(text,encoding='utf-8');p.chmod(0o600)

def read_env(p):
    out={}
    for line in p.read_text(encoding='utf-8').splitlines():
        if not line or line.lstrip().startswith('#') or '=' not in line:continue
        k,v=line.split('=',1);v=v.strip()
        if v.startswith(chr(34)) and v.endswith(chr(34)):v=json.loads(v).replace('$$','$')
        elif v.startswith(chr(39)) and v.endswith(chr(39)):v=v[1:-1].replace(chr(92)+chr(39),chr(39))
        out[k.strip()]=v
    return out

def _only_our_names(apps):
    """The domain has a website or mail too, so Pi-hole answers only for the services (src/shared_domain.py)."""
    import shared_domain
    hosts=shared_domain.names([{'always':True,'url':a.url,'hostname':a.hostname,'routes':a.extra_routes} for a in apps])
    for a in apps:
        if shared_domain.SETTING in a.env:a.env[shared_domain.SETTING]=shared_domain.line(hosts,HOST)

def selected_apps():
    """Core services of the selected notification channel."""
    result=build()
    return [a for a in result if a.slug in core_slugs()]


def render(root,permissions=True,config=None):
    if config is not None:
        configure(config)
    require_config()
    root=Path(root).resolve();root.mkdir(parents=True,exist_ok=True)
    apps=selected_apps();report=[]
    for a in apps:
        a.env=_expand(a.env)
        a.compose=_expand(a.compose)
        a.files={k:(_expand(value),mode) for k,(value,mode) in a.files.items()}
        a.notes=_expand(a.notes)
        a.login=_expand(a.login)
        a.extra_routes=_expand(a.extra_routes)
    if IN_USE:_only_our_names(apps)
    
    for a in apps:
        d=root/a.slug;d.mkdir(exist_ok=True)
        write_env(d/'.env',a.env)
        for path,uid in a.dirs.items():
            q=d/path;q.mkdir(parents=True,exist_ok=True)
            if permissions and os.geteuid()==0:os.chown(q,uid,USER_GID if uid==USER_UID else uid)
        for path,(text,mode)in a.files.items():
            q=d/path;q.parent.mkdir(parents=True,exist_ok=True)
            if not q.exists():
                q.write_text(text);q.chmod(mode)
                # a file inside a folder that belongs to the app user belongs to that user too (Homepage reads and logs there)
                owner=a.dirs.get(Path(path).parts[0]) if len(Path(path).parts)>1 else None
                if owner is not None and permissions and os.geteuid()==0:os.chown(q,owner,USER_GID if owner==USER_UID else owner)
        p=d/'compose.yaml'
        if not p.exists():
            import yaml  # PyYAML is installed in step 2; the services are loaded before it, so it is imported here
            p.write_text(yaml.safe_dump(a.compose,sort_keys=False,allow_unicode=True));p.chmod(0o640)
        report.append({'slug':a.slug,'name':a.name,'group':a.group,'url':a.url,'hostname':a.hostname,'port':a.port,'internal_port':a.internal,'hostnet':a.hostnet,'path':a.path,'scheme':a.scheme,'always':a.slug in core_slugs(),'main':getattr(a,'main','app'),'routes':a.extra_routes,'needs_hardware':a.needs_hardware,'source':a.source,'notes':a.notes,'login':a.login})
    for p in ['_lab','autokuma/monitors']:(root/p).mkdir(parents=True,exist_ok=True)
    for group in sorted({a.group for a in apps}):
        tag=root/'autokuma/monitors'/(category_id(group)+'.json')
        if not tag.exists():tag.write_text(json.dumps({'type':'tag','name':group,'color':'#3B82F6'},indent=2)+'\n')
    dns=[];services={m.ID:m for m in _SERVICES}
    for a in apps:
        if a.internal:dns.append(HOST+' '+a.hostname)
        for host,_,_,_ in a.extra_routes:dns.append(HOST+' '+host)
        if a.internal:
            monitor={'type':'http','name':a.name,'url':a.url,'interval':60,'max_retries':2,'maxredirects':0,'active':a.slug in core_slugs(),'accepted_statuscodes':['200-399','401','403'],'description':'melSanKel: HTTPS domain.',
                     'tag_names':[{'name':category_id(a.group),'value':''}]}
            different=getattr(services.get(a.slug),'monitor',None)
            if different:monitor.update(different(a.url))
            q=root/'autokuma/monitors'/(a.slug+'.json')
            if not q.exists():q.write_text(json.dumps(monitor,indent=2,ensure_ascii=False)+'\n')
    for a in apps:
        extra=getattr(services.get(a.slug),'extra_monitors',None)
        for name,monitor in (extra(HOST,DOMAIN) if extra else {}).items():
            q=root/'autokuma/monitors'/(name+'.json')
            if not q.exists():q.write_text(json.dumps(monitor,indent=2,ensure_ascii=False)+'\n')
    # Pi-hole v6: FTLCONF_misc_dnsmasq_lines is set through the Compose env.
    # Its UI/API cannot change this setting (intentionally read-only).
    # Keep persistent user apps when regenerating the core. On any collision,
    # stop before writing the combined registry instead of losing user data.
    from app_registry import sync as sync_app_registry
    combined = sync_app_registry(root, report)
    # User DNS records belong to deployed apps only. Saved configuration must
    # not change DNS, and core entries continue to use the existing renderer.
    from app_registry import user_dns_records
    dns.extend(user_dns_records(combined, HOST))
    (root/'_lab/pihole-hosts.txt').write_text('\n'.join(dns)+'\n')
    return report

