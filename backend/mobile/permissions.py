from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from .models import SecurityEvent
from .business_access import menu_permissions

def audit(request,action,receipt=None,detail=''):
    SecurityEvent.objects.create(actor=request.user if request.user.is_authenticated else None,receipt=receipt,action=action,route=(request.resolver_match.url_name if request.resolver_match else '')[:80],detail=detail[:240])

def require(*permissions):
    def wrapper(view):
        @login_required
        @wraps(view)
        def checked(request,*args,**kwargs):
            if not any(request.user.has_perm(p) for p in permissions):
                audit(request,'permission_denied');raise PermissionDenied('Tu perfil no está autorizado para esta operación.')
            return view(request,*args,**kwargs)
        return checked
    return wrapper

READ_ROUTES={
 'business_units':'organization.view_businessunit','business_unit_create':'organization.add_businessunit',
 'business_unit_edit':'organization.change_businessunit','business_unit_status':'organization.change_businessunit',
 'accountant':'closing.read_reports','bank_import':'closing.manage_tax',
 'dashboard_v1':'mobile.view_management','documents':'administration.view_document','document_detail':'administration.view_document',
 'settlements_v11':'mobile.view_treasury','treasury_v1':'mobile.view_treasury','movements':'mobile.view_treasury','cheques':'mobile.view_treasury',
 'suppliers_v1':'suppliers.view_supplier','supplier_detail_v1':'suppliers.view_supplier','customers_v1':'sales.view_customer',
 'journal_v1':'mobile.view_accounting','journal_detail_v1':'mobile.view_accounting','ledger':'mobile.view_accounting','accounts_v1':'mobile.view_accounting','operations':'mobile.view_accounting',
 'document_create':'mobile.approve_receipt','settlement_create':'mobile.register_settlement',
 'financial_create':'mobile.register_settlement','transfer_create':'mobile.register_settlement','opening_create':'mobile.register_settlement','clearing_create':'mobile.register_settlement',
 'supplier_create_v1':'mobile.manage_contacts','supplier_edit_v1':'mobile.manage_contacts','customer_create_v1':'mobile.manage_contacts','customer_edit_v1':'mobile.manage_contacts',
 'account_create_v1':'mobile.post_journal','manual_create':'mobile.post_journal',
}
WRITE_ROUTES={'suppliers_v1':'mobile.manage_contacts','customers_v1':'mobile.manage_contacts'}

class SecurityMiddleware:
    def __init__(self,get_response):self.get_response=get_response
    def process_view(self,request,view,args,kwargs):
        name=request.resolver_match.url_name if request.resolver_match else ''
        needed=WRITE_ROUTES.get(name) if request.method=='POST' else None
        needed=needed or READ_ROUTES.get(name)
        declared = menu_permissions(request.resolver_match.view_name) if request.resolver_match else set()
        if declared and not request.user.is_authenticated:
            raise PermissionDenied('Iniciá sesión para acceder a este módulo.')
        if needed:
            declared.add(needed)
        if request.user.is_authenticated and not all(request.user.has_perm(perm) for perm in declared):
            audit(request,'permission_denied');raise PermissionDenied('Tu perfil no permite acceder a este módulo.')
    def __call__(self,request):
        response=self.get_response(request)
        if (request.user.is_authenticated or request.method!='GET') and 'no-store' not in response.get('Cache-Control',''):response['Cache-Control']='no-store, private'
        response['X-Content-Type-Options']='nosniff';response['Referrer-Policy']='same-origin'
        response['Permissions-Policy']='camera=(self), microphone=(), geolocation=()'
        return response

def route_allowed(user,name):
    permissions = menu_permissions(name)
    if name in READ_ROUTES:
        permissions.add(READ_ROUTES[name])
    return all(user.has_perm(permission) for permission in permissions)
