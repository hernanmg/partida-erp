"""Review metadata assembly. Never registers a document or posts a journal."""
from decimal import Decimal
from .pdf_suggestions import LABELS,AMOUNTS

def reconcile(values,fields,issues):
    missing=[key for key in AMOUNTS if key not in values]
    if len(missing)==1 and not any(i.get('severity')=='error' for i in issues):
        signs=dict(net=1,discount=-1,vat=1,taxes=1,total=-1);key=missing[0]
        val=-sum((Decimal(values[k])*signs[k] for k in AMOUNTS if k!=key),Decimal(0))/signs[key]
        if val>=0:
            values[key]=str(val.quantize(Decimal('.01')))
            fields[key]=dict(value=values[key],kind='inferred',source='Conciliación',detail='Único importe faltante en neto − descuento + IVA + tributos = total',confidence=0,page=0)
    if all(key in values for key in AMOUNTS):
        delta=Decimal(values['net'])-Decimal(values['discount'])+Decimal(values['vat'])+Decimal(values['taxes'])-Decimal(values['total'])
        if delta!=0 and not any(i['code']=='totals_mismatch' for i in issues):
            issues.append(dict(code='totals_mismatch',text='Los importes no concilian con el total.',field='total',severity='error'))

def assemble(item,password='',source_choice=None):
    from .receipt_runtime import document_bytes, pdf
    from .inbox import parse_qr,display,qr_data
    from django.core.exceptions import ValidationError
    previous=getattr(item,'suggestions',{}) or {}
    if source_choice and previous.get('extraction'):
        result = previous['extraction']
    elif hasattr(item, 'receipt_bytes'):
        result = document_bytes(item.receipt_bytes, password) if item.receipt_bytes else {'status':'ok'}
    elif item.file and hasattr(item.file, 'storage'):
        with item.file.open('rb') as stream:
            result = document_bytes(stream.read(), password)
    else:
        result = pdf(item.file.path, password) if item.file else {'status':'ok'}
    values=dict(result.get('values',{}));fields=dict(result.get('fields',{}));issues=list(result.get('issues',[]));conflicts=[]
    if result.get('error'):issues.append(dict(code='reader_error',text=result['error'],field='',severity='warning'))
    pdf_values=dict(values);qr_values={};valid=[]
    raw_codes=list(result.get('qr_codes',[]))
    if item.qr:raw_codes.insert(0,item.qr.strip())
    for raw in dict.fromkeys(raw_codes):
        try:
            parsed=parse_qr(raw)
            if qr_data(raw)[1]:issues.append(dict(code='qr_recovered',text='QR con ceros iniciales normalizados: confirmá sus datos.',field='',severity='info'))
            if parsed not in [values for values,raw in valid]:valid.append((parsed,raw))
        except ValidationError:
            issues.append(dict(code='qr_invalid',text='Se detectó un QR no fiscal o con datos no admitidos.',field='',severity='warning'))
    from .qr_status import inspect_codes
    qr_diagnostic,_=inspect_codes(raw_codes,result.get('qr_detection'))
    qr_conflict=len(valid)>1
    if qr_conflict:issues.append(dict(code='multiple_qr',text='Hay QR de comprobantes distintos. Cargá un archivo por factura.',field='',severity='error'))
    qr_raw=''
    source_choice=source_choice or getattr(item,'suggestions',{}).get('source_choice')
    if len(valid)==1:
        qr_values,qr_raw=valid[0]
        for key,value in qr_values.items():
            equal=str(values.get(key))==str(value)
            if key in ('total','exchange_rate') and key in values:equal=Decimal(values[key])==Decimal(value)
            if key in values and not equal:
                conflicts.append(dict(label=LABELS[key],pdf=display(key,values[key]),qr=display(key,value)))
            values[key]=value;fields[key]=dict(value=value,kind='found',source='QR fiscal',detail='Contenido fiscal leído; no valida autenticidad ante ARCA',confidence=100,page=0)
    conflict_keys=[key for key in qr_values if key in pdf_values and (Decimal(str(pdf_values[key]))!=Decimal(str(qr_values[key])) if key in ('total','exchange_rate') else str(pdf_values[key])!=str(qr_values[key]))]
    if conflicts:
        if source_choice and source_choice.get('source')=='pdf':
            values=dict(pdf_values);fields=dict(result.get('fields',{}))
        elif not source_choice:
            for key in conflict_keys:fields[key]=dict(fields[key],kind='pending',source='PDF / QR',detail='Diferencia entre fuentes: elegí PDF o QR antes de confirmar')
        issues.append(dict(code='pdf_qr_conflict',text='PDF y QR difieren en '+str(len(conflicts))+' dato(s). '+('Fuente elegida: '+source_choice['source'].upper()+'.' if source_choice else 'Elegí una fuente o registrá el motivo de tu corrección manual.'),field='',severity='warning' if source_choice else 'error'))
    reconcile(values,fields,issues)
    if not conflicts:source_choice=None
    kinds=dict(found='Encontrado',inferred='Inferido · confirmar',pending='Pendiente')
    rows=[]
    for key,label in LABELS.items():
        field=fields.get(key,{})
        rows.append(dict(key=key,label=label,value=display(key,values[key]) if key in values else 'No identificado',
            source=field.get('source','Completar manualmente'),kind=field.get('kind','pending'),state=kinds[field.get('kind','pending')],detail=field.get('detail','')))
    counts={kind:sum(row['kind']==kind for row in rows) for kind in kinds}
    issues=list({(i['code'],i.get('field','')):i for i in issues}.values())
    return dict(initial=values,pdf_values=pdf_values,qr_values=qr_values,qr_raw=qr_raw,qr_conflict=qr_conflict,conflicts=conflicts,
        fields=fields,rows=rows,issues=issues,counts=counts,net_breakdown=result.get('net_breakdown', {}),vat_breakdown=result.get('vat_breakdown',[]),pages=result.get('pages',[]),
        table_count=result.get('table_count',0),status=result.get('status','ok'),password_required=result.get('status')=='password_required',reader_version=2,
        qr_diagnostic=qr_diagnostic,source_choice=source_choice,source_conflict=bool(conflicts and not source_choice),extraction=result)
