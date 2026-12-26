#!/usr/bin/env bash
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_root
requires generate
check_host
mlsk internal bootstrap-dns

ip="$(cfg network.host_ip)"
domain="$(cfg domain.name)"
# The check comes first and needs nothing from the owner: no device or router is pointed at Pi-hole (R4, 25.3).
python3 - "$domain" "$ip" <<'PYDNS'
import secrets,socket,struct,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/'src'))
from terminal_format import status,command_block
name='vault.'+sys.argv[1];expected=sys.argv[2];identifier=secrets.randbits(16)
question=b''.join(bytes([len(label)])+label.encode('ascii') for label in name.split('.'))+b'\0'+struct.pack('!HH',1,1)
packet=struct.pack('!HHHHHH',identifier,0x0100,1,0,0,0)+question
def skip_name(data,offset):
    while True:
        size=data[offset];offset+=1
        if size==0:return offset
        if size & 0xc0==0xc0:return offset+1
        if size>63:raise ValueError('Invalid DNS name')
        offset+=size
try:
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as connection:
        connection.settimeout(5);connection.sendto(packet,(expected,53));data,peer=connection.recvfrom(65535)
    received,flags,questions,answers,_,_=struct.unpack_from('!HHHHHH',data)
    if peer[0]!=expected or received!=identifier or not flags & 0x8000 or flags & 0x020f:
        raise ValueError('Pi-hole returned an unsuccessful DNS response')
    offset=12
    for _ in range(questions):offset=skip_name(data,offset)+4
    addresses=set()
    for _ in range(answers):
        offset=skip_name(data,offset)
        kind,cls,ttl,length=struct.unpack_from('!HHIH',data,offset);offset+=10
        if kind==1 and cls==1 and length==4:addresses.add(socket.inet_ntoa(data[offset:offset+length]))
        offset+=length
    if addresses!={expected}:raise ValueError('Pi-hole did not resolve the application domain to this server')
except (OSError,ValueError,IndexError,struct.error) as error:
    status('  ✗','Pi-hole DNS verification failed: '+str(error),'error')
    command_block('mlsk logs pihole','bash install.sh continue')
    raise SystemExit(1)
PYDNS
# Pi-hole answers its own names above without any upstream; public names need one (VM networks block 9.9.9.9).
python3 "$ROOT/src/dns_upstream.py" repair "$ROOT" quiet
ok 'DNS works for your services and the internet'
complete dns-core
