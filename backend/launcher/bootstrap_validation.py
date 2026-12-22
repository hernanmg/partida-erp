import os
import sys
from validation_env import ROOT, PRIVATE, DATABASE, DB_ADMIN, DB_APP, HOST, PORT
from validation_env import bootstrap_cluster, connect, secrets_config, start_cluster, assert_target

sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'iphone_runtime/python')]


def setup():
    os.environ['DJANGO_SETTINGS_MODULE'] = 'ia_erp.settings'
    import django
    django.setup()


def use_database(name, *, admin=False):
    from django.db import connections
    connections.close_all()
    connections['default'].settings_dict.update(
        NAME=name, USER=DB_ADMIN if admin else DB_APP,
        PASSWORD=secrets_config()['admin' if admin else 'app'],
    )


def privileges(conn):
    from psycopg import sql
    app = sql.Identifier(DB_APP)
    conn.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(app))
    conn.execute(sql.SQL('GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO {}').format(app))
    conn.execute(sql.SQL('GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {}').format(app))
    conn.execute(sql.SQL('GRANT DELETE ON django_session, closing_match TO {}').format(app))
    conn.execute(sql.SQL('REVOKE INSERT, UPDATE ON auth_user FROM {}').format(app))
    conn.execute(sql.SQL('GRANT UPDATE (last_login) ON auth_user TO {}').format(app))
    conn.execute(sql.SQL('REVOKE INSERT, UPDATE ON validation_identity, django_migrations, auth_permission, auth_group, auth_group_permissions, auth_user_groups, auth_user_user_permissions, django_content_type FROM {}').format(app))
    conn.execute(sql.SQL('REVOKE UPDATE ON mobile_securityevent, administration_auditevent, administration_receiptrevision, suppliers_supplierchange, closing_event FROM {}').format(app))


def main():
    from psycopg import sql
    bootstrap_cluster()
    start_cluster()
    config = secrets_config()
    app = sql.Identifier(DB_APP)
    db = sql.Identifier(DATABASE)
    with connect('postgres', admin=True) as admin:
        if not admin.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (DB_APP,)).fetchone():
            admin.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}').format(app, sql.Literal(config['app'])))
        for name in ('postgres', 'template1'):
            admin.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM PUBLIC').format(sql.Identifier(name)))
        if not admin.execute('SELECT 1 FROM pg_database WHERE datname=%s', (DATABASE,)).fetchone():
            admin.execute(sql.SQL('CREATE DATABASE {}').format(db))
        admin.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(db))
        admin.execute(sql.SQL('GRANT CONNECT ON DATABASE {} TO {}').format(db, app))
    setup()
    use_database(DATABASE, admin=True)
    from django.core.management import call_command
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from django.db import transaction, connections
    from administration.services import standard
    from organization.models import Company
    from mobile.business_access import ACCOUNTANT_GROUP, sync_accountant_group
    call_command('migrate', interactive=False, verbosity=0)
    with transaction.atomic():
        if not Company.objects.exists():
            call_command('seed_myanmar', verbosity=0)
        assert list(Company.objects.values_list('legal_name','cuit')) == [('Myanmar SAS','30718772563')]
        for code in ('AP','AR','VAT_IN','VAT_OUT','EXP','SALE','FEE','INT','FX_LOSS','FX_GAIN','CHECK','ECHEQ','EQUITY'):
            standard(code)
        group, _ = Group.objects.get_or_create(name=ACCOUNTANT_GROUP)
        sync_accountant_group()
        for username, label in [('propietario','Propietario'), ('contadora','Contadora')]:
            user, created = get_user_model().objects.get_or_create(
                username=username, defaults={'first_name':label,'is_active':False})
            if created:
                user.set_unusable_password()
                user.save(update_fields=['password'])
            user.groups.add(group)
    connections.close_all()
    with connect(admin=True) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS validation_identity (marker text PRIMARY KEY)')
        conn.execute('INSERT INTO validation_identity VALUES (%s) ON CONFLICT DO NOTHING', (config['marker'],))
        privileges(conn)
    assert_target()
    print('MYANMAR_VALIDATION_BOOTSTRAPPED')


if __name__ == '__main__':
    main()
