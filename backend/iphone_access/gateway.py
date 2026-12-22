"""The only trusted proxy is local Tailscale Serve; no forwarded headers authenticate a user."""
from datetime import datetime,timezone
from pathlib import Path
import mimetypes,logging,time

log=logging.getLogger('ia_erp.iphone')
DENIED=('/acceso-local','/estado-local','/__runtime__','/__gateway__','/admin','/media')
class PrivateGateway:
    def __init__(self,app,config,static_root):self.app=app;self.config=config;self.static_root=Path(static_root).resolve()
    def __call__(self,environ,start_response):
        def failure(status,message):
            body=message.encode('utf-8');start_response(status,[('Content-Type','text/plain; charset=utf-8'),('Content-Length',str(len(body))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff')]);return [body]
        if datetime.now(timezone.utc)>=self.config.expires:return failure('403 Forbidden','La prueba iPhone finalizó. Solicitá una nueva habilitación al responsable de IA ERP.')
        if environ.get('REMOTE_ADDR')!='127.0.0.1':return failure('403 Forbidden','Este acceso requiere la conexión privada autorizada.')
        if environ.get('HTTP_HOST') not in (self.config.host,self.config.host+':443','127.0.0.1:18019'):
            return failure('400 Bad Request','La dirección no corresponde a la prueba autorizada.')
        # This header is replaced by Tailscale Serve after authenticating the VPN peer.
        # A local Windows owner is part of the trusted computing base, as with any loopback reverse proxy.
        login=environ.get('HTTP_TAILSCALE_USER_LOGIN','').strip().lower()
        member=self.config.members.get(login)
        if not member:return failure('403 Forbidden','Tu identidad no está habilitada para esta prueba. No se realizó ninguna operación.')
        path=environ.get('PATH_INFO','/')
        if any(path==p or path.startswith(p+'/') for p in DENIED):return failure('404 Not Found','Este acceso no está disponible desde el iPhone.')
        if '\\' in path or any(part in ('.','..') for part in path.split('/')):return failure('400 Bad Request','La dirección solicitada no es válida.')
        for key in tuple(environ):
            if key.startswith('HTTP_X_FORWARDED_') or key in ('HTTP_FORWARDED','REMOTE_USER','HTTP_REMOTE_USER','HTTP_AUTHORIZATION'):environ.pop(key,None)
        environ['HTTP_HOST']=self.config.host;environ['SERVER_NAME']=self.config.host;environ['SERVER_PORT']='443';environ['wsgi.url_scheme']='https'
        environ['iaerp.iphone.principal']=member['username']
        if path.startswith('/static/'):
            file=(self.static_root/path[len('/static/'):]).resolve()
            if not file.is_relative_to(self.static_root) or not file.is_file() or file.suffix.lower() not in ('.css','.js','.png','.svg','.ico','.woff','.woff2'):
                return failure('404 Not Found','Recurso no disponible.')
            body=file.read_bytes();mime=mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
            if file.suffix=='.js':mime='application/javascript'
            start_response('200 OK',[('Content-Type',mime),('Content-Length',str(len(body))),('Cache-Control','public, max-age=300'),('X-Content-Type-Options','nosniff')]);return [body]
        started=time.monotonic()
        def logged(status,headers,exc_info=None):
            # Do not record user email, cookies, QR contents, preview tokens, queries or forms.
            route='/revision/prueba/[temporal]/' if path.startswith('/revision/prueba/') else '/mobile/compartir/[temporal]/' if path.startswith('/mobile/compartir/') else path
            log.info('%s %s status=%s elapsed=%.2f',environ.get('REQUEST_METHOD'),route,status.split()[0],time.monotonic()-started)
            return start_response(status,headers,exc_info)
        return self.app(environ,logged)
