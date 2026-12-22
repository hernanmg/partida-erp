from django.db import transaction
from suppliers.models import Supplier

CUIT_FIELDS=("cuit","tax_id","document_number","identification_number")
NAME_FIELDS=("legal_name","business_name","company_name","name","razon_social")
ACTIVE_FIELDS=("active","is_active")

def digits(v):
    return "".join(ch for ch in str(v or "") if ch.isdigit())

def formatted(v):
    d=digits(v)
    return f"{d[:2]}-{d[2:10]}-{d[10:]}" if len(d)==11 else str(v or "").strip()

def field_names():
    return {f.name for f in Supplier._meta.fields}

def first_field(candidates):
    names=field_names()
    return next((x for x in candidates if x in names),None)

def find_supplier_by_cuit(cuit):
    field=first_field(CUIT_FIELDS)
    if not field or not cuit:
        return None
    target=digits(cuit)
    for s in Supplier.objects.all():
        if digits(getattr(s,field,""))==target:
            return s
    return None

@transaction.atomic
def get_or_create_supplier_from_invoice(name,cuit):
    existing=find_supplier_by_cuit(cuit)
    if existing:
        return existing,False
    kwargs={}
    nf=first_field(NAME_FIELDS)
    cf=first_field(CUIT_FIELDS)
    af=first_field(ACTIVE_FIELDS)
    if nf: kwargs[nf]=(name or "Proveedor detectado").strip()
    if cf: kwargs[cf]=formatted(cuit)
    if af: kwargs[af]=True
    supplier=Supplier.objects.create(**kwargs)
    return supplier,True
