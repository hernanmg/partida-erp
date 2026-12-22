from pathlib import Path
from .arca_reader_v2 import analyze_arca_pdf
from .supplier_autocreate import get_or_create_supplier_from_invoice

def enrich_from_uploaded_pdf(item):
    if not item.file:
        return item
    path=Path(item.file.path)
    if path.suffix.lower()!=".pdf":
        return item
    try:
        result=analyze_arca_pdf(path)
        for field in [
            "issuer_cuit","receiver_cuit","issue_date","invoice_type_code",
            "point_of_sale","invoice_number","net_amount","discount_amount","vat_amount",
            "other_taxes","total","authorization_code","authorization_type"
        ]:
            value=result.get(field)
            if value is not None and value!="":
                setattr(item,field,value)

        supplier=result.get("supplier")
        created=False
        if not supplier and result.get("issuer_cuit"):
            supplier,created=get_or_create_supplier_from_invoice(
                result.get("issuer_name"),result.get("issuer_cuit")
            )
        if supplier:
            item.supplier=supplier

        item.confidence=max(item.confidence or 0,result.get("confidence",0))
        item.status="parsed" if item.confidence>=70 else "review"

        notes=[]
        if result.get("issuer_name"):
            notes.append(f"Emisor detectado: {result['issuer_name']}.")
        if created:
            notes.append("Proveedor creado y asignado automáticamente.")
        elif supplier:
            notes.append("Proveedor existente asignado automáticamente.")
        if result.get("invoice_letter")=="C":
            notes.append("Factura C: no discrimina IVA.")
        item.error_message=" ".join(notes)
        item.save()
        return item
    except Exception as exc:
        item.status="review"
        item.error_message=f"El comprobante requiere revisión: {exc}"
        item.save()
        return item
