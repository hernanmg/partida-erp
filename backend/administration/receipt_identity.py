"""Fiscal identity messages; never changes companies, parties or accounting rules."""
from django.core.exceptions import ValidationError
from organization.models import Company
from suppliers.models import Supplier
from .validation import cuit

def formatted(value):
    try:
        raw=cuit(value);return raw[:2]+'-'+raw[2:10]+'-'+raw[10:]
    except ValidationError:return str(value or 'no identificado')

def normalized(value):
    try:return cuit(value)
    except ValidationError:return None

def report(metadata,company=None,supplier=None):
    values=metadata.get('initial',{})
    # An unresolved QR must not silently redefine the receiver printed on the PDF.
    if metadata.get('source_conflict'):
        values={**values,**{k:v for k,v in metadata.get('pdf_values',{}).items() if k in ('issuer_cuit','receiver_cuit')}}
    issuer=normalized(values.get('issuer_cuit'));receiver=normalized(values.get('receiver_cuit'))
    companies=list(Company.objects.filter(active=True));suppliers=list(Supplier.objects.filter(active=True))
    matching_companies=[obj for obj in companies if normalized(obj.cuit)==receiver] if receiver else []
    matching_suppliers=[obj for obj in suppliers if normalized(obj.cuit)==issuer] if issuer else []
    if company is None:company=matching_companies[0] if len(matching_companies)==1 else companies[0] if len(companies)==1 else None
    if supplier is None:supplier=matching_suppliers[0] if len(matching_suppliers)==1 else None
    checks=[]
    if receiver and company and receiver!=normalized(company.cuit):
        checks.append(dict(field='receiver_cuit',text=f'CUIT receptor leído: {formatted(receiver)}. La empresa «{company.legal_name}» tiene {formatted(company.cuit)}. Revisá el registro Empresa / Unidad de negocio.',level='error'))
    elif receiver and not matching_companies:
        checks.append(dict(field='receiver_cuit',text=f'No hay una empresa activa con el CUIT receptor {formatted(receiver)}. Revisá el registro Empresa.',level='error'))
    if issuer and supplier and issuer!=normalized(supplier.cuit):
        checks.append(dict(field='issuer_cuit',text=f'CUIT emisor leído: {formatted(issuer)}. El proveedor «{supplier.business_name}» tiene {formatted(supplier.cuit)}. Revisá Proveedores.',level='error'))
    elif issuer and not matching_suppliers:
        checks.append(dict(field='issuer_cuit',text=f'No hay un proveedor activo con el CUIT emisor {formatted(issuer)}. Revisá Proveedores; la prueba no crea ni modifica ese registro.',level='error'))
    return dict(checks=checks,blocked=bool(checks),company=company,supplier=supplier,issuer=formatted(issuer),receiver=formatted(receiver))

def demo_receiver_mismatch(metadata):
    """Only a CUIT identified for a different recipient triggers demo retention."""
    from django.conf import settings
    if not getattr(settings, 'ERP_SYNTHETIC_DEMO', False):
        return False
    receivers = {
        normalized(metadata.get('qr_values', {}).get('receiver_cuit')),
        normalized(metadata.get('pdf_values', {}).get('receiver_cuit'))
        if metadata.get('extraction', {}).get('fields', {}).get('receiver_cuit', {}).get('kind') != 'inferred'
        else None,
    } - {None}
    if not receivers:
        return False
    active = {normalized(value) for value in Company.objects.filter(active=True).values_list('cuit', flat=True)}
    return bool(receivers - active)


def validate_form(form):
    data=form.cleaned_data;unit=data.get('unit');party=data.get('party');flow=data.get('flow')
    if not unit or not party:return True
    company=unit.company;expected={'issuer_cuit':party if flow=='purchase' else company,'receiver_cuit':company if flow=='purchase' else party}
    valid=True
    for field,obj in expected.items():
        try:actual=cuit(data.get(field));wanted=cuit(obj.cuit)
        except ValidationError as exc:form.add_error(field,exc);valid=False;continue
        if actual==wanted:continue
        is_company=obj is company
        record='empresa' if is_company else 'proveedor' if flow=='purchase' else 'cliente'
        name=company.legal_name if is_company else obj.business_name
        destination='Empresa / Unidad de negocio' if is_company else 'Proveedores' if flow=='purchase' else 'Clientes'
        role='emisor' if field=='issuer_cuit' else 'receptor'
        selection='La empresa seleccionada' if is_company else 'El proveedor seleccionado' if flow=='purchase' else 'El cliente seleccionado'
        form.add_error(field,f'CUIT {role} leído: {formatted(actual)}. {selection} «{name}» tiene {formatted(wanted)}. Revisá {destination}.')
        valid=False
    return valid
