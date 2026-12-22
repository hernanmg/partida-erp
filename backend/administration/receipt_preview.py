"""Temporary reader sandbox: memory-only reports, no model saves or ledger services."""
from pathlib import Path
from types import SimpleNamespace
import secrets,tempfile,time,hashlib,threading
from django.core.cache.backends.locmem import LocMemCache
from .receipt_review import assemble

ROOT=Path(__file__).resolve().parents[2]
TTL=15*60
store=LocMemCache('iaerp-v13-reading-only',{'TIMEOUT':TTL,'OPTIONS':{'MAX_ENTRIES':8,'CULL_FREQUENCY':2}})
moved=LocMemCache('iaerp-v13-moved-reading-only',{'TIMEOUT':TTL,'OPTIONS':{'MAX_ENTRIES':100}})
timers={}
lock=threading.RLock()

def analyze_bytes(data, qr='', password=''):
    return assemble(SimpleNamespace(file=None, receipt_bytes=data, qr=qr, suggestions={}), password=password)


def create(user,data=b'',qr='',password='',filename='',metadata=None):
    if len(data)>10*1024*1024:raise ValueError('El PDF supera 10 MB.')
    metadata=metadata or analyze_bytes(data,qr,password)
    token=secrets.token_urlsafe(24)
    result=dict(user_id=user.pk,created=time.time(),expires=time.time()+TTL,file=data,filename=Path(filename).name,
        sha256=hashlib.sha256(data).hexdigest() if data else '',qr=qr,metadata=metadata)
    store.set(token,result,timeout=TTL)
    with lock:
        while len(timers)>=8:discard(next(iter(timers)))
        timer=threading.Timer(TTL,discard,args=(token,));timer.daemon=True;timers[token]=timer;timer.start()
    return token

def get(token,user):
    value=store.get(token)
    if not value or value['user_id']!=user.pk:return None
    return value

def update(token,value):
    remaining=max(0,int(value['expires']-time.time()))
    if remaining:store.set(token,value,timeout=remaining)
    else:store.delete(token)

def reread(token,value,password=''):
    value['metadata']=analyze_bytes(value['file'],value['qr'],password)
    update(token,value)

def choose(token,value,choice):
    item=SimpleNamespace(file=SimpleNamespace(path='memory-preview') if value['file'] else None,qr=value['qr'],suggestions=value['metadata'])
    value['metadata']=assemble(item,source_choice=choice);update(token,value)

def discard(token):
    store.delete(token)
    with lock:
        timer=timers.pop(token,None)
        if timer:timer.cancel()
