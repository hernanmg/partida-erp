from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import io
import json
import secrets
import zipfile
from psycopg import sql
from validation_env import (
    DATABASE, DB_ADMIN, DB_APP, HOST, PORT, PRIVATE, PILOT_DB_PREFIX, assert_target,
    atomic_private, connect, crypt, pg_command, secrets_config,
)

MEDIA = PRIVATE / 'media'
BACKUPS = PRIVATE / 'backups'
TABLES = (
    'organization_company', 'organization_businessunit', 'organization_costcenter',
    'accounting_account', 'suppliers_supplier', 'sales_customer', 'administration_document',
    'administration_settlement', 'administration_movement', 'administration_operation',
    'accounting_journalentry', 'accounting_journalline', 'administration_inboxitem',
    'administration_receiptrevision', 'mobile_receiptenvelope', 'treasury_financialaccount',
    'closing_period', 'closing_fiscaldetail', 'closing_officialbatch', 'closing_statement',
    'closing_bankline', 'closing_match',
)


def count_rows(connection):
    return {table: connection.execute(sql.SQL('SELECT count(*) FROM {}').format(
        sql.Identifier(table))).fetchone()[0] for table in TABLES}


def db_cli(database):
    return ['-h', HOST, '-p', str(PORT), '-U', DB_ADMIN, '-d', database]


def make_backup():
    """Call while web requests are stopped or held by the launcher's maintenance lock."""
    assert_target()
    with connect(admin=True, autocommit=False) as database:
        database.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        snapshot = database.execute('SELECT pg_export_snapshot()').fetchone()[0]
        rows = count_rows(database)
        dump = pg_command('pg_dump', db_cli(DATABASE) + ['-Fc','--no-owner','--no-privileges','--snapshot',snapshot],
                          password=secrets_config()['admin'])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('database.dump', dump)
        documents = {}
        for path in sorted(MEDIA.rglob('*')):
            if path.is_file():
                if path.is_symlink() or not path.resolve().is_relative_to(MEDIA.resolve()):
                    raise RuntimeError('Adjunto fuera de la carpeta protegida.')
                raw = path.read_bytes()
                crypt(raw, decrypt=True)
                name = path.relative_to(MEDIA).as_posix()
                documents[name] = hashlib.sha256(raw).hexdigest()
                archive.writestr('media/' + name, raw)
        archive.writestr('manifest.json', json.dumps(dict(
            database=DATABASE, rows=rows, dump_sha256=hashlib.sha256(dump).hexdigest(), documents=documents,
        )))
    label = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(4)
    target = BACKUPS / ('myanmar-' + label + '.dpapi')
    atomic_private(target, crypt(buffer.getvalue()))
    return target


@contextmanager
def restored_copy(path):
    path = Path(path).resolve()
    if path.parent != BACKUPS.resolve() or not path.name.startswith('myanmar-') or path.suffix != '.dpapi':
        raise ValueError('Solo se admite un respaldo de esta instancia.')
    with zipfile.ZipFile(io.BytesIO(crypt(path.read_bytes(), decrypt=True))) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        dump = archive.read('database.dump')
        if manifest['database'] != DATABASE or hashlib.sha256(dump).hexdigest() != manifest['dump_sha256']:
            raise ValueError('El archivo de base no coincide con el manifiesto.')
        for name, expected in manifest['documents'].items():
            raw = archive.read('media/' + name)
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError('Un adjunto no coincide con el manifiesto.')
            crypt(raw, decrypt=True)
    name = PILOT_DB_PREFIX + secrets.token_hex(8)
    with connect('postgres', admin=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        try:
            admin.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(name)))
            pg_command('pg_restore', db_cli(name) + ['--exit-on-error','--no-owner','--no-privileges'],
                       data=dump, password=secrets_config()['admin'])
            with connect(name, admin=True) as restored:
                if count_rows(restored) != manifest['rows']:
                    raise RuntimeError('Los registros restaurados difieren del respaldo.')
                from bootstrap_validation import privileges
                privileges(restored)
            admin.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(sql.Identifier(name),sql.Identifier(DB_APP)))
            yield name, manifest
        finally:
            admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
