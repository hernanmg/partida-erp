"""Private validation entry point. The local launcher never imports or starts it."""
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from validation_env import HOST, PRIVATE, ROOT, assert_target

PORT = 18027
APPROVAL = PRIVATE / 'remote-validation-approved.json'
TAILSCALE = Path(r'C:\Program Files\Tailscale\tailscale.exe')
DENIED = {'admin', 'media', 'private-media', 'acceso-local', 'estado-local', '__runtime__'}


@contextmanager
def web_and_backup_lock():
    """Coordinate the local app, private app and encrypted backup on this Windows session."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    kernel.ReleaseMutex.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.CreateMutexW(None, False, 'Local\\IAERPMyanmar13WebAndBackup')
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if kernel.WaitForSingleObject(handle, 120_000) not in (0, 128):
            raise TimeoutError('La validación está ocupada. Reintentá en un momento.')
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


def tailscale_json(*args):
    result = subprocess.run([str(TAILSCALE), *args], capture_output=True, check=True,
                            timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(result.stdout)


def node_address(status):
    node = status.get('Self') or {}
    hostname = (node.get('DNSName') or '').rstrip('.').lower()
    if (status.get('BackendState') != 'Running' or not node.get('Online') or node.get('Tags')
            or not re.fullmatch(r'[a-z0-9-]+\.[a-z0-9-]+\.ts\.net', hostname)):
        raise ValueError('La laptop necesita una sesión personal activa en Tailscale y un nombre DNS privado.')
    addresses = [ipaddress.ip_address(value) for value in node.get('TailscaleIPs') or []]
    if not addresses or any(not any(address in network for network in (
        ipaddress.ip_network('100.64.0.0/10'), ipaddress.ip_network('fd7a:115c:a1e0::/48')
    )) for address in addresses):
        raise ValueError('El nodo no tiene direcciones privadas de Tailscale verificables.')
    return hostname, [str(address) for address in addresses]


def config():
    if not APPROVAL.is_file():
        raise ValueError('El acceso externo está pendiente de aprobación.')
    data = json.loads(APPROVAL.read_text(encoding='utf-8'))
    host, identity = data['host'], data['identity'].strip().casefold()
    expires = datetime.fromisoformat(data['approved_until'])
    if not re.fullmatch(r'[a-z0-9-]+\.[a-z0-9-]+\.ts\.net', host):
        raise ValueError('El nombre aprobado no corresponde a Tailscale.')
    if not re.fullmatch(r'[^\s@]+@[^\s@]+', identity) or data.get('mfa_mode') != 'erp_totp':
        raise ValueError('Falta comprobar la identidad personal y su segundo factor.')
    if expires.tzinfo is None or expires <= datetime.now(timezone.utc):
        raise ValueError('La autorización venció.')
    return host, identity, expires


class Gateway:
    def __init__(self, app, approved):
        self.app = app
        self.approved = approved

    def __call__(self, environ, start_response):
        try:
            current = config()
        except (OSError, ValueError, KeyError, TypeError):
            current = None
        host, identity, _ = self.approved
        if (current != self.approved or environ.get('REMOTE_ADDR') != HOST
                or environ.get('HTTP_HOST') not in (host, host + ':443', f'{HOST}:{PORT}')
                or environ.get('HTTP_TAILSCALE_USER_LOGIN', '').strip().casefold() != identity):
            start_response('403 Forbidden', [('Content-Length', '0'), ('Cache-Control', 'no-store')])
            return []
        path = environ.get('PATH_INFO', '/')
        parts = path.lstrip('/').split('/')
        if '\\' in path or any(part in ('.', '..') for part in parts) or parts[0] in DENIED:
            start_response('404 Not Found', [('Content-Length', '0'), ('Cache-Control', 'no-store')])
            return []
        for key in tuple(environ):
            if key.startswith(('HTTP_X_FORWARDED_', 'HTTP_TAILSCALE_')) or key in {
                'HTTP_FORWARDED', 'REMOTE_USER', 'HTTP_REMOTE_USER', 'HTTP_AUTHORIZATION',
            }:
                environ.pop(key)
        environ.update(HTTP_HOST=host, SERVER_NAME=host, SERVER_PORT='443')
        environ['wsgi.url_scheme'] = 'https'
        with web_and_backup_lock():
            return self.app(environ, start_response)


def main():
    if sys.argv[1:] == ['--address']:
        host, _ = node_address(tailscale_json('status', '--json'))
        print(f'https://{host}/inicio/')
        return
    if len(sys.argv) == 3 and sys.argv[1] == '--plan':
        identity = sys.argv[2].strip().casefold()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+', identity):
            raise ValueError('IndicÃ¡ la identidad de Tailscale de la contadora.')
        host, addresses = node_address(tailscale_json('status', '--json'))
        aliases = {f'myanmar-v{ipaddress.ip_address(address).version}': address for address in addresses}
        tests = {'src': identity, 'accept': [f'{alias}:443' for alias in aliases],
                 'deny': [f'{alias}:{port}' for alias in aliases for port in (5432, 55435, 55436, 18016, 18026, PORT)]}
        print(f'https://{host}/inicio/')
        print(json.dumps({'hosts': aliases, 'grants': [
            {'src': [identity], 'dst': list(aliases), 'ip': ['tcp:443']}
        ], 'tests': [tests]}, indent=2))
        return
    if sys.argv[1:] != ['--serve-approved']:
        raise ValueError('Modo no autorizado.')
    approved = config()
    host, _ = node_address(tailscale_json('status', '--json'))
    if host != approved[0]:
        raise ValueError('La dirección del nodo cambió desde la aprobación.')
    if tailscale_json('funnel', 'status', '--json').get('AllowFunnel'):
        raise ValueError('Hay una configuración de Funnel. No se iniciará el acceso privado.')
    assert_target()
    sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'iphone_runtime/python')]
    os.environ['DJANGO_SETTINGS_MODULE'] = 'ia_erp.settings_remote_validation'
    from django.core.wsgi import get_wsgi_application
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from waitress import create_server
    app = StaticFilesHandler(get_wsgi_application())
    server = create_server(Gateway(app, approved), host=HOST, port=PORT, threads=4,
                           expose_tracebacks=False, max_request_body_size=12 * 1024 * 1024,
                           inbuf_overflow=13 * 1024 * 1024, outbuf_overflow=16 * 1024 * 1024,
                           channel_timeout=120)
    try:
        server.run()
    finally:
        server.close()


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        if isinstance(exc, ValueError):
            print(str(exc), file=sys.stderr)
        else:
            print('No se pudo preparar el acceso privado.', file=sys.stderr)
        raise SystemExit(2)
