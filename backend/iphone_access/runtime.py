"""Process ownership and authenticated shutdown for this one optional gateway."""
from pathlib import Path
import json,secrets,time
from urllib.request import Request,build_opener,ProxyHandler
from .config import ROOT,CONFIG,load_config,ConfigurationError

STATE=ROOT/'.runtime/iphone-gateway.json'
PORT=18019
RECOVERY=ROOT/'.runtime/iphone-recovery.json'

def maintain_gateway():
    """Called by the existing supervisor. No consent file means no start, no network setup."""
    from process_owner import identity,listener,atomic_json
    if not CONFIG.exists():
        if STATE.exists():stop_gateway()
        return 'disabled',''
    try:config=load_config()
    except ConfigurationError as exc:
        if STATE.exists():stop_gateway()
        return 'error',str(exc)
    if STATE.exists():
        state=json.loads(STATE.read_text(encoding='utf-8'))
        if state.get('release')!=str(ROOT) or state.get('kind')!='iphone-gateway-v1':return 'error','El registro iPhone pertenece a otra instancia; no se intervino.'
        process=state.get('process')
        if process and identity(process['pid'])==process:
            if listener(PORT)==process:return 'running','Acceso privado iPhone disponible.'
            return 'starting','Preparando el acceso privado iPhone…'
    if listener(PORT):return 'error','El puerto privado está ocupado; no se cerró ningún proceso ajeno.'
    try:recovery=json.loads(RECOVERY.read_text(encoding='utf-8'))
    except FileNotFoundError:recovery={'attempts':[],'authorization':config.approved_at.isoformat()}
    if recovery.get('authorization')!=config.approved_at.isoformat():recovery={'attempts':[],'authorization':config.approved_at.isoformat()}
    if recovery.get('halted'):return 'error','La recuperación del acceso iPhone quedó detenida. Requiere un reintento explícito del responsable; la laptop sigue disponible.'
    now=time.time();attempts=[t for t in recovery['attempts'] if now-t<300]
    if attempts and now-attempts[-1]<20:return 'starting','Esperando la comprobación del acceso iPhone…'
    if len(attempts)>=3:
        recovery['halted']=True;atomic_json(RECOVERY,recovery)
        return 'error','La recuperación del acceso iPhone se detuvo tras tres intentos en cinco minutos. La laptop sigue disponible.'
    attempts.append(now);recovery['attempts']=attempts;atomic_json(RECOVERY,recovery)
    import subprocess
    from runtime_local import PYTHON,env
    flags=subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP
    with (ROOT/'iphone_boot.log').open('ab') as log:
        kwargs=dict(cwd=ROOT,env=env(),stdin=subprocess.DEVNULL,stdout=log,stderr=log,close_fds=True)
        try:subprocess.Popen([str(PYTHON),'-B',str(ROOT/'iphone_gateway.py'),'--serve'],creationflags=flags|subprocess.CREATE_BREAKAWAY_FROM_JOB,**kwargs)
        except OSError as exc:
            if exc.winerror!=5:raise
            subprocess.Popen([str(PYTHON),'-B',str(ROOT/'iphone_gateway.py'),'--serve'],creationflags=flags,**kwargs)
    return 'starting','Iniciando el acceso privado iPhone de forma independiente.'

class Control:
    def __init__(self,app,nonce,stop_event):self.app=app;self.nonce=nonce;self.stop_event=stop_event
    def __call__(self,environ,start_response):
        path=environ.get('PATH_INFO','')
        if not path.startswith('/__gateway__'):return self.app(environ,start_response)
        allowed=environ.get('REMOTE_ADDR')=='127.0.0.1' and secrets.compare_digest(environ.get('HTTP_X_IAERP_GATEWAY',''),self.nonce)
        if not allowed:
            start_response('403 Forbidden',[('Content-Length','0'),('Cache-Control','no-store')]);return [b'']
        if path=='/__gateway__/stop' and environ.get('REQUEST_METHOD')=='POST':
            self.stop_event.set();start_response('202 Accepted',[('Content-Length','0'),('Cache-Control','no-store')]);return [b'']
        if path=='/__gateway__/identity' and environ.get('REQUEST_METHOD')=='GET':
            from process_owner import identity
            import os
            body=json.dumps({'release':str(ROOT),'process':identity(os.getpid()),'kind':'iphone-gateway-v1'}).encode()
            start_response('200 OK',[('Content-Type','application/json'),('Content-Length',str(len(body))),('Cache-Control','no-store')]);return [body]
        start_response('404 Not Found',[('Content-Length','0')]);return [b'']

def stop_gateway():
    from process_owner import identity,listener
    if not STATE.exists():return # Preparation is dormant; no other process is touched.
    state=json.loads(STATE.read_text(encoding='utf-8'))
    if state.get('release')!=str(ROOT) or state.get('kind')!='iphone-gateway-v1':raise RuntimeError('El control iPhone no pertenece a esta versión; no se cerró ningún proceso.')
    process=state.get('process')
    if not process or identity(process['pid'])!=process:return
    if listener(PORT)!=process:raise RuntimeError('El puerto iPhone cambió de propietario. No se cerrará otro servicio.')
    nonce=state['nonce'];opener=build_opener(ProxyHandler({}))
    req=Request('http://127.0.0.1:18019/__gateway__/identity',headers={'X-IAERP-Gateway':nonce})
    with opener.open(req,timeout=4) as response:remote=json.load(response)
    if remote!={'release':str(ROOT),'process':process,'kind':'iphone-gateway-v1'}:raise RuntimeError('No se pudo verificar el proceso iPhone.')
    req=Request('http://127.0.0.1:18019/__gateway__/stop',data=b'',method='POST',headers={'X-IAERP-Gateway':nonce})
    with opener.open(req,timeout=4):pass
    deadline=time.monotonic()+25
    while time.monotonic()<deadline:
        if identity(process['pid'])!=process:return
        time.sleep(.2)
    raise RuntimeError('El acceso iPhone no confirmó su cierre. No se cerró PostgreSQL.')
