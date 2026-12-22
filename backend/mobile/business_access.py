"""Explicit business access for the accountant, independent of admin privileges."""
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import connections, transaction


ACCOUNTANT_ROLE = 'Contadora — Acceso integral'
ACCOUNTANT_GROUP = 'IA ERP 1.3 · ' + ACCOUNTANT_ROLE
ACCOUNTANT_DEMO = 'contadora_demo'

BUILTIN = {
    'mobile': {
        'receive_receipt', 'review_receipt', 'approve_receipt', 'view_all_receipts',
        'view_receiptenvelope', 'view_management', 'view_treasury', 'view_accounting',
        'register_settlement', 'post_journal', 'manage_contacts',
    },
    'administration': {
        'view_operation', 'view_auditevent', 'view_document', 'add_document',
        'view_inboxitem', 'view_receiptrevision', 'view_settlement', 'add_settlement',
        'view_movement', 'add_movement', 'view_cheque', 'change_cheque',
    },
    'accounting': {'view_account', 'add_account', 'view_journalentry', 'add_journalentry', 'view_journalline'},
    'organization': {'view_company', 'view_businessunit', 'add_businessunit', 'change_businessunit', 'view_costcenter'},
    'suppliers': {'view_supplier', 'add_supplier', 'change_supplier', 'view_supplierchange'},
    'sales': {'view_customer', 'add_customer', 'change_customer'},
    'treasury': {'view_financialaccount', 'add_financialaccount'},
    'closing': {'read_reports', 'manage_tax', 'approve_close'},
}

TECHNICAL_APPS = {'admin', 'auth', 'contenttypes', 'sessions', 'security', 'iphone_access'}
FUNCTIONAL_PREFIXES = ('view_', 'add_', 'change_', 'approve_', 'execute_', 'report_', 'register_')
PROTECTED_TERMS = {
    'admin', 'auth', 'credential', 'credentials', 'database', 'delete', 'destroy',
    'group', 'groups', 'password', 'permission', 'permissions', 'purge', 'remote',
    'role', 'roles', 'secret', 'secrets', 'security', 'superuser', 'token', 'user', 'users',
}


def future_modules():
    """Opt in from a module's AppConfig using its own reviewed business codenames."""
    for config in apps.get_app_configs():
        if config.label in BUILTIN or config.label in TECHNICAL_APPS:
            continue
        declared = getattr(config, 'erp_business_permissions', ())
        safe = {
            code for code in declared if isinstance(code, str) and code.isidentifier()
            and code.isascii() and code.startswith(FUNCTIONAL_PREFIXES)
            and not PROTECTED_TERMS.intersection(code.lower().split('_'))
        }
        if safe:
            yield config, safe


def business_menu():
    for config, allowed in future_modules():
        for section, label, route, codename in getattr(config, 'erp_business_menu', ()):
            if codename in allowed and ':' in route:
                yield section, label, route, f'{config.label}.{codename}'


def menu_permissions(route):
    return {permission for _, _, name, permission in business_menu() if name == route}


def sync_accountant_group(using='default'):
    """Refresh an existing group after Django creates installed permissions."""
    group = Group.objects.using(using).filter(name=ACCOUNTANT_GROUP).first()
    if group is None:
        return
    policy = {**BUILTIN, **{config.label: codes for config, codes in future_modules()}}
    permissions = Permission.objects.using(using).filter(content_type__app_label__in=policy)
    group.permissions.set(
        permission for permission in permissions.select_related('content_type')
        if permission.codename in policy[permission.content_type.app_label]
    )


def sync_after_migrate(sender, using, **kwargs):
    # Django creates permissions for each app in installation order.
    # Refresh once, after the final app with models has created its permissions.
    model_apps = [config for config in apps.get_app_configs() if config.models_module is not None]
    if using == 'default' and model_apps and sender == model_apps[-1]:
        sync_accountant_group(using)


@transaction.atomic
def configure_accountant_demo():
    database = connections['default'].settings_dict
    if (not getattr(settings, 'ERP_SYNTHETIC_DEMO', False)
            or str(database['PORT']) != '55435'
            or database['NAME'] not in ('ia_erp_administrativo_demo_v13', 'test_ia_erp_administrativo_demo_v13')):
        raise RuntimeError('La cuenta de demostración solo se configura en la base aislada de IA ERP 1.3.')
    group, _ = Group.objects.get_or_create(name=ACCOUNTANT_GROUP)
    sync_accountant_group()
    user, created = get_user_model().objects.select_for_update().get_or_create(username=ACCOUNTANT_DEMO)
    user.first_name = ACCOUNTANT_ROLE
    user.is_staff = False
    user.is_superuser = False
    if created:
        user.set_unusable_password()
    user.save()
    user.groups.set([group])
    user.user_permissions.clear()
    return user
