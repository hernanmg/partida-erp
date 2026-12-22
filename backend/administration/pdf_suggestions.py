"""Conservative, local PDF proposals. Never creates business or accounting records."""
import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from pypdf import PdfReader
from django.core.exceptions import ValidationError
from .validation import cuit, money, rate

LABELS = {'document_type':'tipo de comprobante','letter':'letra','point_of_sale':'punto de venta',
          'number':'número','date':'fecha','due_date':'vencimiento','issuer_cuit':'CUIT emisor','receiver_cuit':'CUIT receptor',
          'net':'neto antes de descuento','discount':'descuento','vat':'IVA','taxes':'otros impuestos',
          'total':'total','currency':'moneda','exchange_rate':'cotización'}
AMOUNTS = ('net','discount','vat','taxes','total')

def normalized(text):
    return ''.join(c for c in unicodedata.normalize('NFKD',text) if not unicodedata.combining(c)).upper()

def amount(raw):
    raw=raw.replace(' ','')
    # Decimal and grouping conventions must be explicit; 1.234 is ambiguous.
    if ',' in raw:
        if not re.fullmatch(r'-?(?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,2}',raw): raise ValueError()
        raw=raw.replace('.','').replace(',','.')
    elif not re.fullmatch(r'-?\d+(?:\.\d{1,2})?',raw): raise ValueError()
    result=money(raw)
    if result<0 or result>=Decimal('100000000000000'): raise ValueError()
    return str(result.quantize(Decimal('.01')))

def parse_text(text):
    lines=[normalized(x.strip()) for x in text.splitlines() if x.strip()]
    joined='\n'.join(lines); values={};warnings=[]; candidates={};vat_invalid=False
    def offer(key,value):
        candidates.setdefault(key,set()).add(str(value))
    def valid(key,raw,convert):
        try: offer(key,convert(raw))
        except (ValueError,ValidationError,OverflowError):
            warnings.append('El PDF contiene un valor inválido para '+LABELS[key]+'. Completalo manualmente.')
    type_match=re.search(r'\b(FACTURA|NOTA\s+DE\s+CREDITO|NOTA\s+DE\s+DEBITO)\s+([ABCM])\b',joined)
    if type_match:
        offer('document_type',{'FACTURA':'invoice','NOTA DE CREDITO':'credit','NOTA DE DEBITO':'debit'}[re.sub(r'\s+',' ',type_match[1])])
        offer('letter',type_match[2])
    code=re.search(r'\bCOD(?:IGO)?\.?\s*[:N°º.]*\s*0*(\d{1,3})\b',joined)
    if code:
        from .inbox import TYPES
        if int(code[1]) in TYPES:
            kind,letter=TYPES[int(code[1])];offer('document_type',kind);offer('letter',letter)
    for line in lines:
        currency=re.search(r'^MONEDA\s*:\s*(ARS|PES|USD|DOL|PESOS|DOLARES)\b',line)
        if currency: offer('currency','USD' if currency[1] in ('USD','DOL','DOLARES') else 'ARS')
        for key,pattern,maximum in [('point_of_sale',r'PUNTO\s+DE\s+VENTA\s*:?\s*(\d+)',99999),('number',r'(?:COMP\.?\s*(?:NRO|NUMERO|N[°º])\.?|NUMERO\s+DE\s+COMPROBANTE)\s*:?\s*(\d+)',99999999)]:
            match=re.search(pattern,line)
            if match:
                def integer(raw,maximum=maximum):
                    value=int(raw)
                    if not 1<=value<=maximum: raise ValueError()
                    return value
                valid(key,match[1],integer)
        date_match=re.search(r'(?:FECHA(?:\s+DE\s+EMISION)?\s*:?\s*|^)(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})(?:\s|$)',line)
        if date_match:
            valid('date',date_match[1],lambda x:datetime.strptime(x,'%d/%m/%Y' if '/' in x else '%Y-%m-%d').date().isoformat())
        # Only assign CUITs with a clear role. A bare first CUIT is a proposal for issuer.
        cuits=re.findall(r'(?<!\d)(?:\d{2}-\d{8}-\d|\d{11})(?!\d)',line)
        for raw in cuits:
            if 'EMISOR' in line or 'PROVEEDOR' in line: key='issuer_cuit'
            elif any(word in line for word in ('RECEPTOR','CLIENTE','COMPRADOR')): key='receiver_cuit'
            elif re.fullmatch(r'(?:\d{2}-\d{8}-\d|\d{11})',line): key='issuer_cuit'
            elif re.match(r'^CUIT\s*:',line): key='receiver_cuit'
            else:
                warnings.append('Se encontró un CUIT sin contraparte identificable; revisá emisor y receptor.');continue
            valid(key,raw,cuit)
        # One labeled amount per line; never derive net, IVA, discount or taxes from total.
        key=None
        if re.match(r'^(?:IMPORTE\s+)?(?:NETO(?:\s+GRAVADO)?|NETO\s+ANTES\s+DE\s+DESCUENTO)\b',line): key='net'
        elif re.match(r'^(?:IMPORTE\s+)?(?:DESCUENTO|BONIFICACION)\b',line): key='discount'
        elif re.match(r'^(?:IMPORTE\s+)?(?:TOTAL\s+IVA|IVA\s+TOTAL|IVA)\b',line): key='vat'
        elif re.match(r'^(?:IMPORTE\s+)?OTROS\s+(?:IMPUESTOS|TRIBUTOS)\b',line): key='taxes'
        elif re.match(r'^(?:IMPORTE\s+)?TOTAL\b',line): key='total'
        if key:
            # Strip rates (21%, etc.) first, so a tax rate is never an amount.
            tail=re.sub(r'\d+(?:[.,]\d+)?\s*%','',line)
            tokens=re.findall(r'(?<![\w])(-?\d[\d.,]*)(?![\w])',tail)
            if len(tokens)==1:
                if key=='vat' and not ('TOTAL' in line):
                    try:
                        vat_rate=re.search(r'\d+(?:[.,]\d+)?\s*%',line)
                        candidates.setdefault('_vat_lines',[]).append((vat_rate[0].replace(' ','') if vat_rate else 'IVA',amount(tokens[0])))
                    except (ValueError,ValidationError):
                        vat_invalid=True;warnings.append('El IVA del PDF no pudo interpretarse. Revisalo manualmente.')
                else: valid(key,tokens[0],amount)
            else:
                if key=='vat': vat_invalid=True
                warnings.append('El importe de '+LABELS[key]+' es ambiguo en el PDF. Completalo manualmente.')
    vat_lines=candidates.pop('_vat_lines',[])
    if vat_lines:
        if len({key for key,value in vat_lines})!=len(vat_lines):
            vat_invalid=True;warnings.append('El PDF repite líneas de IVA. No se sumaron para evitar duplicaciones; revisá el impuesto total.')
        if not vat_invalid:
            summed=str(sum((Decimal(x) for key,x in vat_lines),Decimal(0)).quantize(Decimal('.01')))
            offer('vat',summed)
    for key,found in candidates.items():
        if len(found)==1: values[key]=next(iter(found))
        else: warnings.append('Hay varios valores posibles para '+LABELS[key]+' en el PDF. Completalo manualmente.')
    if 'currency' in values:
        matches=re.findall(r'^COTIZACION(?:\s+ARS)?\s*:\s*([\d.,]+)\s*$',joined,re.M)
        if len(matches)==1:
            try: values['exchange_rate']=str(rate(values['currency'],matches[0].replace(',','.')))
            except ValidationError: warnings.append('La cotización del PDF es inválida. Completala manualmente.')
    # A post-discount net cannot be treated as the form's pre-discount net.
    if 'net' in values and Decimal(values.get('discount','0'))>0 and not re.search(r'NETO\s+ANTES\s+DE\s+DESCUENTO',joined):
        values.pop('net');warnings.append('Hay un descuento: confirmá el neto antes de descuento; el PDF puede mostrarlo ya descontado.')
    if all(k in values for k in AMOUNTS):
        if Decimal(values['net'])-Decimal(values['discount'])+Decimal(values['vat'])+Decimal(values['taxes'])!=Decimal(values['total']):
            warnings.append('Los importes del PDF no concilian: neto − descuento + IVA + otros impuestos debe coincidir con el total.')
    return values,list(dict.fromkeys(warnings))

def extract_pdf(path):
    reader=PdfReader(path,strict=False)
    if reader.is_encrypted:
        raise ValueError('PDF protegido con contraseña. Adjuntá una copia sin contraseña o transcribí sus datos.')
    if len(reader.pages)>10:
        raise ValueError('El PDF supera las 10 páginas admitidas para lectura. Usá un archivo por comprobante o transcribí sus datos.')
    texts=[]
    for page in reader.pages:
        content=page.get_contents()
        if content and len(content.get_data())>4_000_000:
            raise ValueError('El contenido del PDF es demasiado complejo para lectura automática. Transcribí sus datos.')
        texts.append(page.extract_text() or '')
        if sum(map(len,texts))>200000: raise ValueError('El PDF contiene demasiado texto. Usá un archivo por comprobante.')
    text='\n'.join(texts)
    if not text.strip():
        raise ValueError('El PDF no contiene texto legible. Puede ser un escaneo: transcribí los datos o agregá su QR. No se realizó OCR.')
    return parse_text(text)
