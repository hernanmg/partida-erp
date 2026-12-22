from django.contrib.auth.models import Group,Permission
from django.contrib.auth import get_user_model
BASE={'administration.view_operation','mobile.view_receiptenvelope'}
CONTACTS={'suppliers.view_supplier','sales.view_customer','organization.view_company','organization.view_businessunit','organization.view_costcenter'}
REVIEW={'mobile.receive_receipt','mobile.review_receipt','mobile.view_all_receipts','administration.view_document'}|BASE|CONTACTS
ROLES={
 'Recepción':BASE|{'mobile.receive_receipt'},
 'Revisión':REVIEW,
 'Tesorería':BASE|CONTACTS|{'mobile.view_management','mobile.view_treasury','mobile.register_settlement','administration.view_document','administration.view_settlement','administration.add_settlement','administration.add_operation','treasury.add_financialaccount'},
 'Consulta gerencial':BASE|CONTACTS|{'mobile.view_management','mobile.view_treasury','mobile.view_accounting','mobile.view_all_receipts','administration.view_document','administration.view_settlement'},
}
PROFILE_USERS={'Administración':'administracion_demo','Recepción':'recepcion_demo','Revisión':'revision_demo','Tesorería':'tesoreria_demo','Consulta gerencial':'consulta_demo'}

def configure_roles():
    all_permissions=list(Permission.objects.select_related('content_type').all())
    for label,username in PROFILE_USERS.items():
        group,_=Group.objects.get_or_create(name='IA ERP 1.3 · '+label)
        permissions=all_permissions if label=='Administración' else [p for p in all_permissions if p.content_type.app_label+'.'+p.codename in ROLES[label]]
        group.permissions.set(permissions)
        user,created=get_user_model().objects.get_or_create(username=username,defaults={'is_active':True,'first_name':label})
        if created:user.set_unusable_password();user.save()
        user.groups.add(group)
    return PROFILE_USERS
