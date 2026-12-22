"""Local-only configuration and PostgreSQL control for Myanmar validation."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import secrets
import subprocess

ROOT = Path(__file__).resolve().parent
if ROOT.name != 'validacion_myanmar_v1_3' or ROOT.is_relative_to(Path.home() / 'OneDrive'):
    raise RuntimeError('Carpeta de validación inesperada.')
PRIVATE = ROOT / 'private'
CLUSTER = PRIVATE / 'postgresql'
VAULT = PRIVATE / 'configuration.dpapi'
PG = Path(r'C:\Program Files\PostgreSQL\17\bin')
HOST = '127.0.0.1'
PORT = 55436
WEB = 18026
DATABASE = 'ia_erp_myanmar_validacion_v13'
DB_ADMIN = 'myanmar_validation_admin'
DB_APP = 'myanmar_validation_app'
PILOT_DB_PREFIX = 'verify_myanmar_v13_'
FRESH_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class Blob(ctypes.Structure):
    _fields_ = [('length', wintypes.DWORD), ('address', ctypes.c_void_p)]


def crypt(data, *, decrypt=False):
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    output = Blob()
    function = (ctypes.windll.crypt32.CryptUnprotectData if decrypt
                else ctypes.windll.crypt32.CryptProtectData)
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise RuntimeError('Windows no pudo abrir el almacén protegido de este usuario.')
    try:
        return ctypes.string_at(output.address, output.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(output.address))


def atomic_private(path, data):
    temporary = path.with_name(path.name + '.writing')
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def secrets_config():
    return json.loads(crypt(VAULT.read_bytes(), decrypt=True))


def make_configuration():
    if VAULT.exists():
        return secrets_config()
    if CLUSTER.exists():
        raise RuntimeError('Hay datos locales pero falta su configuración protegida.')
    data = {key: secrets.token_urlsafe(48) for key in ('admin', 'app', 'django', 'marker')}
    atomic_private(VAULT, crypt(json.dumps(data).encode()))
    return data


def pg_command(program, args, *, data=None, password=None, timeout=90):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PG', 'DJANGO_', 'DB_'))}
    if password is not None:
        env.update(PGPASSWORD=password, PGCONNECT_TIMEOUT='5')
    command = [str(PG / (program + '.exe')), *map(str, args)]
    options = dict(env=env, cwd=ROOT, timeout=timeout, creationflags=FRESH_FLAGS)
    if program == 'pg_ctl':
        with (PRIVATE / 'postgresql-control.log').open('ab') as log:
            completed = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log,
                                       stderr=subprocess.STDOUT, close_fds=True, **options)
    else:
        completed = subprocess.run(command, input=data, capture_output=True, **options)
    if completed.returncode:
        raise RuntimeError(f'{program} falló (código {completed.returncode}). Revise el registro local.')
    return completed.stdout


def bootstrap_cluster():
    config = make_configuration()
    if (CLUSTER / 'PG_VERSION').is_file():
        return
    pwfile = PRIVATE / 'init-password.tmp'
    try:
        pwfile.write_text(config['admin'] + '\n', encoding='ascii')
        pg_command('initdb', ['-D', CLUSTER, '-U', DB_ADMIN, '--auth=scram-sha-256',
                              '--encoding=UTF8', '--no-locale', '--pwfile', pwfile])
        with (CLUSTER / 'postgresql.conf').open('a', encoding='ascii') as out:
            out.write(f"\nlisten_addresses = '{HOST}'\nport = {PORT}\npassword_encryption = 'scram-sha-256'\n")
    finally:
        pwfile.unlink(missing_ok=True)


def connect(database=DATABASE, *, admin=False, autocommit=True):
    import psycopg
    if database not in (DATABASE, 'postgres') and not database.startswith(PILOT_DB_PREFIX):
        raise ValueError('Base fuera de validación.')
    if not admin and database == 'postgres':
        raise ValueError('La aplicación no puede conectar a la base de mantenimiento.')
    config = secrets_config()
    return psycopg.connect(
        host=HOST, hostaddr=HOST, port=PORT, dbname=database, user=DB_ADMIN if admin else DB_APP,
        password=config['admin' if admin else 'app'], sslmode='disable', connect_timeout=4,
        autocommit=autocommit,
    )


def start_cluster():
    if not (CLUSTER / 'PG_VERSION').is_file():
        raise RuntimeError('La base de validación todavía no está inicializada.')
    import psycopg
    try:
        with connect('postgres', admin=True) as conn:
            assert conn.execute('SELECT inet_server_port(), current_user').fetchone() == (PORT, DB_ADMIN)
        return
    except psycopg.OperationalError:
        pg_command('pg_ctl', ['-D', CLUSTER, '-l', PRIVATE / 'postgresql.log', '-w', '-t', '25', 'start'])
    with connect('postgres', admin=True) as conn:
        assert conn.execute('SELECT inet_server_port(), current_user').fetchone() == (PORT, DB_ADMIN)


def assert_target():
    with connect() as conn:
        actual = conn.execute('SELECT current_database(), current_user, inet_server_port(), marker FROM validation_identity').fetchone()
        if actual != (DATABASE, DB_APP, PORT, secrets_config()['marker']):
            raise RuntimeError('Identidad de la base de validación incorrecta.')
