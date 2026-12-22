import base64
import json
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlparse,parse_qs
from django.core.exceptions import ValidationError
import logging
import re
from .pdf_suggestions import extract_pdf, LABELS, AMOUNTS
from .validation import cuit, money, rate

TYPES={1:('invoice','A'),2:('debit','A'),3:('credit','A'),6:('invoice','B'),7:('debit','B'),8:('credit','B'),11:('invoice','C'),12:('debit','C'),13:('credit','C'),51:('invoice','M'),52:('debit','M'),53:('credit','M')}

def integer(value,maximum):
    if isinstance(value,bool) or not re.fullmatch(r'[0-9]+',str(value)): raise ValueError()
    value=int(value)
    if not 1<=value<=maximum: raise ValueError()
    return value

def display(key,value):
    if key=='document_type': return {'invoice':'Factura','debit':'Nota de débito','credit':'Nota de crédito'}.get(value,value)
    if key in ('date','due_date'): return datetime.strptime(str(value),'%Y-%m-%d').strftime('%d/%m/%Y')
    if key in AMOUNTS: return format(Decimal(value),',.2f').replace(',','_').replace('.',',').replace('_','.')
    return str(value)
def qr_data(raw):
    """Decode locally; tolerate leading-zero integer identifiers from legacy emitters."""
    raw=raw.strip()
    if len(raw)>16384:raise ValueError()
    if raw.startswith(('http://','https://')):
        parsed=urlparse(raw)
        if parsed.hostname not in ('www.afip.gob.ar','afip.gob.ar','www.arca.gob.ar','arca.gob.ar'):
            raise ValidationError('El QR no corresponde a un dominio fiscal admitido. No se abrió el enlace.')
        if parsed.username or parsed.password or parsed.port not in (None,80,443) or parsed.path.rstrip('/') != '/fe/qr':
            raise ValidationError('Se leyó un enlace, pero no tiene el formato de QR de factura ARCA/AFIP. No se abrió el enlace.')
        # parse_qs interprets a literal plus as a form-space. Fiscal payloads
        # may use standard Base64, where that character is significant.
        values = parse_qs(parsed.query).get('p', [])
        if len(values) != 1:
            raise ValueError()
        raw = values[0].replace(' ', '+')
    decoded=raw if raw.startswith('{') else base64.b64decode(raw+'='*(-len(raw)%4), altchars=b'-_', validate=True).decode('utf-8')
    try:return json.loads(decoded),False
    except json.JSONDecodeError:
        # Repair only numeric identifiers, never amounts, dates, strings or punctuation.
        pattern=r'("(?:ver|cuit|ptoVta|tipoCmp|nroCmp|tipoDocRec|nroDocRec|codAut)"\s*:\s*)(0[0-9]+)(?=\s*[,}])'
        repaired=re.sub(pattern,lambda m:m[1]+str(int(m[2])),decoded)
        if repaired==decoded:raise
        return json.loads(repaired),True

def parse_qr(raw):
    try:
        data,_recovered=qr_data(raw)
        if not isinstance(data, dict) or str(data.get('ver', 1)) != '1':
            raise ValueError()
        receiver = {}
        if 'nroDocRec' in data or 'tipoDocRec' in data:
            receiver_type = str(data.get('tipoDocRec', 80))
            if receiver_type == '80':
                receiver['receiver_cuit'] = cuit(data['nroDocRec'])
            elif receiver_type == '99':
                if str(data.get('nroDocRec', 0)) != '0': raise ValueError()
            elif receiver_type == '96':
                integer(data['nroDocRec'],99999999)  # DNI is not a CUIT.
            elif receiver_type in ('86','87'):
                cuit(data['nroDocRec'])  # CUIL/CDI checksum; never invent a receiver CUIT.
            elif receiver_type == '94':
                integer(data['nroDocRec'],99999999999999999999)
            else:
                raise ValidationError('QR leído: el tipo de documento del receptor no está soportado. Completá los datos manualmente.')
        fiscal_type=integer(data['tipoCmp'],999)
        if fiscal_type not in TYPES:
            raise ValidationError('QR leído: el tipo de comprobante no está soportado por el circuito actual. Revisalo y completá la carga manual.')
        if data['moneda'] not in ('PES','DOL','ARS','USD'):
            raise ValidationError('QR leído: la moneda no está soportada por el circuito actual, que admite pesos y dólares.')
        if 'tipoCodAut' in data and data['tipoCodAut'] not in ('A','E'):
            raise ValidationError('QR leído: el tipo de autorización debe ser CAE o CAEA.')
        if 'codAut' in data and not re.fullmatch(r'[0-9]{14}', str(data['codAut'])):
            raise ValidationError('QR leído: el código de autorización no tiene los 14 dígitos esperados.')
        kind,letter=TYPES[fiscal_type]
        currency={'PES':'ARS','DOL':'USD','ARS':'ARS','USD':'USD'}[data['moneda']]
        total=money(data['importe'])
        if not Decimal('0.01')<=total<Decimal('100000000000000'): raise ValueError()
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',data['fecha']): raise ValueError()
        return dict(document_type=kind,letter=letter,point_of_sale=integer(data['ptoVta'],99999),number=integer(data['nroCmp'],99999999),
            date=datetime.strptime(data['fecha'],'%Y-%m-%d').date().isoformat(),issuer_cuit=cuit(data['cuit']),
            currency=currency,exchange_rate=str(rate(currency,data['ctz'])),total=str(total),**receiver)
    except ValidationError: raise
    except Exception: raise ValidationError('El QR está incompleto, es inválido o corresponde a un tipo/moneda no soportado.')

def analyze(item,password='',source_choice=None):
    from .receipt_review import assemble
    return apply_reading(item, assemble(item, password, source_choice))


def apply_reading(item, metadata):
    counts=metadata['counts']
    item.suggestions=metadata
    item.warnings=f"{counts['found']} encontrados · {counts['inferred']} inferidos · {counts['pending']} pendientes."
    if metadata['status'] in ('unreadable','error','timeout','busy'):
        logging.getLogger(__name__).warning('PDF extraction failed inbox=%s exception=PDFReadError status=%s',item.pk,metadata['status'])
        item.warnings=next((issue['text'] for issue in metadata['issues'] if issue['code']=='reader_error'),item.warnings)
    # Never overwrite a receipt already approved concurrently.
    type(item).objects.filter(pk=item.pk,document__isnull=True).update(suggestions=metadata,warnings=item.warnings)
    return item

def validate_review(item, data):
    if item.suggestions.get('qr_conflict'):
        raise ValidationError('Hay QR de comprobantes distintos. Cargue un archivo por comprobante.')
    if item.suggestions.get('source_conflict') and not data.get('correction_reason'):
        raise ValidationError('PDF y QR se contradicen. Elija y confirme la fuente antes de contabilizar.')
    if data.get('correction_reason'):
        return
    if (item.suggestions.get('source_choice') or {}).get('source')=='pdf' and item.suggestions.get('conflicts'):return
    parsed = item.suggestions.get('qr_values') or {}
    if not parsed and not item.suggestions.get('reader_version') and item.qr.strip():
        parsed = parse_qr(item.qr)
    if parsed:
        for key,expected in parsed.items():
            actual=data[key]
            if key in ('issuer_cuit','receiver_cuit'): actual=cuit(actual)
            elif key in ('total','exchange_rate'): actual=Decimal(str(actual));expected=Decimal(str(expected))
            else: actual=str(actual);expected=str(expected)
            if actual!=expected: raise ValidationError('La revisión no coincide con el QR en '+key+'. Revise el comprobante antes de contabilizar.')
