"""Field proposals with provenance. No persistence, no accounting operations."""
import re
from datetime import datetime
from decimal import Decimal
from django.core.exceptions import ValidationError
from .pdf_suggestions import normalized, amount, LABELS, AMOUNTS
from .validation import cuit, rate

TOKEN=r'(?<![\w])[-+]?\d[\d.,]*(?![\w%])'
DATE=r'(\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{4}-\d{2}-\d{2})'
PATTERNS={
 'net':r'(?:IMPORTE\s+)?NETO(?:\s+(?:GRAVADO|ANTES\s+DE\s+DESCUENTO))?',
 '_subtotal':r'SUB\s*TOTAL',
 'discount':r'(?:IMPORTE\s+)?(?:DESCUENTO|BONIFICACION|BONIF\.?)(?:\s*\([^)]*\))?',
 'vat':r'(?:IMPORTE\s+)?(?:TOTAL\s+IVA|IVA\s+TOTAL|IVA)(?:\s*\(?\d+(?:[.,]\d+)?\s*%\)?)?',
 'taxes':r'(?:IMPORTE\s+)?OTROS\s+(?:TRIBUTOS|IMPUESTOS)',
 'total':r'(?:IMPORTE\s+)?TOTAL',
 '_exempt':r'(?:IMPORTE\s+)?(?:NETO\s+)?EXENTO',
 '_untaxed':r'(?:IMPORTE\s+)?(?:NETO\s+)?NO\s+GRAVADO',
}
ANCHOR=re.compile('|'.join('(?P<'+key+'>'+value+r')(?=\W|$)' for key,value in PATTERNS.items()))

def number(raw):
    # Accept both explicit decimal conventions; reject ambiguous grouping-only values.
    raw=raw.strip().replace(' ','').lstrip('+')
    if ',' in raw and '.' in raw and raw.rfind('.')>raw.rfind(','):
        if not re.fullmatch(r'-?\d{1,3}(?:,\d{3})+\.\d{1,2}',raw):raise ValueError()
        raw=raw.replace(',','')
    return amount(raw)

def date(raw):
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}',raw):return datetime.strptime(raw,'%Y-%m-%d').date().isoformat()
    return datetime.strptime(re.sub(r'[.-]','/',raw),'%d/%m/%Y').date().isoformat()

def parse_records(records,tables=()):
    candidates={};issues=[];vat_lines=[];discounts=[];unassigned=[];fields={};values={};net_parts={}
    def issue(code,text,key='',severity='warning'):
        item=dict(code=code,text=text,field=key,severity=severity)
        if item not in issues:issues.append(item)
    def offer(key,value,record,kind='found',detail=''):
        candidates.setdefault(key,[]).append(dict(value=str(value),kind=kind,source=record.get('source','PDF'),page=record.get('page',1),detail=detail,confidence=record.get('confidence',100)))
    def checked(key,raw,convert,record,kind='found',detail=''):
        try:offer(key,convert(raw),record,kind,detail)
        except (ValueError,ValidationError,TypeError):issue('invalid_'+key,'Revisá '+LABELS.get(key,key)+': lectura inválida.',key)
    full='\n'.join(normalized(r['text']) for r in records)
    from .inbox import TYPES
    for record in records:
        line=normalized(record['text']);line=re.sub(r'\s+',' ',line).strip()
        code=re.search(r'\bCO\s*D(?:IGO)?\.?\s*(?:N[°ºO]?\.?\s*)?[:.]*\s*0*(\d{1,3})\b',line)
        if code and int(code[1]) in TYPES:
            kind,letter=TYPES[int(code[1])];offer('document_type',kind,record);offer('letter',letter,record)
        match=re.search(r'\b(FACTURA|NOTA DE CREDITO|NOTA DE DEBITO)\s+([ABCM])\b',line)
        if not match:match=re.search(r'\b([ABCM])\s+(FACTURA|NOTA DE CREDITO|NOTA DE DEBITO)\b',line)
        if match:
            typ,letter=(match[1],match[2]) if len(match[2])==1 else (match[2],match[1])
            offer('document_type',{'FACTURA':'invoice','NOTA DE CREDITO':'credit','NOTA DE DEBITO':'debit'}[typ],record);offer('letter',letter,record)
        def integer(raw,limit):
            val=int(raw)
            if not 1<=val<=limit:raise ValueError()
            return val
        for key,pattern,limit in [('point_of_sale',r'PUNTO\s+DE\s+VENTA\s*:?\s*(\d+)',99999),('number',r'(?:COMP\.?\s*(?:NRO|NUMERO|N[°º])\.?|NUMERO DE COMPROBANTE)\s*:?\s*(\d+)',99999999)]:
            match=re.search(pattern,line)
            if match:checked(key,match[1],lambda x,limit=limit:integer(x,limit),record)
        for match in re.finditer(r'(?<!\d)(\d{1,5})\s*-\s*(\d{1,8})(?!\d)',line):
            labels=list(re.finditer(r'CUIT|\bFAR\b|FACTURA|COMP\.?|NRO\.?|NUMERO|N[Oº°]\s*[:.]',line[:match.start()]))
            if labels and labels[-1][0]!='CUIT' and match.start()-labels[-1].end()<24:
                checked('point_of_sale',match[1],lambda x:integer(x,99999),record);checked('number',match[2],lambda x:integer(x,99999999),record)
        match=re.search(r'\bFECHA(?:\s+DE\s+EMISION)?\s*:?\s*'+DATE,line)
        if not match:match=re.fullmatch(DATE,line)
        if match:checked('date',match[1],date,record)
        due = re.search(r'\b(?:FECHA\s+DE\s+)?VENCIMIENTO(?:\s+DE\s+PAGO)?\s*:?\s*' + DATE, line)
        if due:
            checked('due_date', due[1], date, record)
        match=re.search(r'\b(?:MONEDA|DIVISA)\s*:?\s*(ARS|PES|PESOS|USD|DOL|DOLARES)\b',line)
        if match:offer('currency','USD' if match[1] in ('USD','DOL','DOLARES') else 'ARS',record)
        if re.match(r'^(?:IMPORTE\s+)?TOTAL\b', line):
            if re.search(r'\b(?:USD|DOLARES)\b', line):
                offer('currency', 'USD', record)
            elif re.search(r'\b(?:ARS|PESOS)\b', line):
                offer('currency', 'ARS', record)
        match=re.search(r'\b(?:COTIZACION(?:\s+ARS)?|TIPO\s+DE\s+CAMBIO)\s*:?\s*([\d.,]+)',line)
        if match:
            try:offer('exchange_rate',str(Decimal(match[1].replace(',','.'))),record)
            except Exception:issue('invalid_exchange_rate','Revisá la cotización.','exchange_rate')
        # CUITs are assigned by explicit role first; page order is only an inference.
        cuits=list(re.finditer(r'(?<!\d)(?:\d{2}\s*-\s*\d{8}\s*-\s*\d|\d{11})(?!\d)',line))
        for match in cuits:
            prefix=line[max(0,match.start()-40):match.start()]
            if not ('CUIT' in prefix or len(cuits)==1 and re.fullmatch(r'[\d\s-]+',line)):continue
            try:value=cuit(match[0])
            except ValidationError:issue('invalid_cuit','Hay un CUIT ilegible o con dígito verificador incorrecto.','issuer_cuit');continue
            if re.search(r'(?:EMISOR|PROVEEDOR)\s*:?\s*$',prefix):offer('issuer_cuit',value,record)
            elif re.search(r'(?:RECEPTOR|CLIENTE|COMPRADOR)\s*:?\s*$',prefix):offer('receiver_cuit',value,record)
            elif re.search(r'CUIT\s*:?\s*$',prefix) or re.fullmatch(r'[\d\s-]+',line):unassigned.append((value,record))
        matches=list(ANCHOR.finditer(line))
        for index,match in enumerate(matches):
            key=match.lastgroup;tail=line[match.end():matches[index+1].start() if index+1<len(matches) else len(line)]
            if key=='vat' and ('RESPONSABLE' in line or 'CONDICION' in line or 'ALIC' in line):continue
            tail=re.sub(r'\(?\s*\d+(?:[.,]\d+)?\s*%\s*\)?','',tail)
            tokens=re.findall(TOKEN,tail)
            if len(tokens)!=1:
                # Headers with no amount are not contradictory data.
                if tokens:issue('ambiguous_'+key,'Revisá '+LABELS.get(key,'el importe')+': hay varios valores.',key)
                continue
            try:val=number(tokens[0])
            except (ValueError,ValidationError):issue('invalid_'+key,'Revisá '+LABELS.get(key,'el importe')+': formato inválido.',key);continue
            if key=='vat' and 'TOTAL' not in match[0]:
                tax_rate=re.search(r'(\d+(?:[.,]\d+)?)\s*%',match[0]);vat_lines.append(dict(rate=tax_rate[1].replace(',','.') if tax_rate else '',amount=val,record=record))
            elif key=='discount':discounts.append((re.sub(r'\([^)]*\)','',match[0]).strip(),val,record))
            elif key in ('_exempt','_untaxed'):net_parts.setdefault(key,[]).append((val,record))
            else:offer(key,val,record)
    # Logical tax tables support several rates and independent taxable bases.
    for table in tables:
        rows=table.get('rows',[])
        if not rows:continue
        for h,header in enumerate(rows[:200]):
            names=[normalized(str(x or '')) for x in header]
            rates=[i for i,x in enumerate(names) if 'ALIC' in x or 'TASA' in x]
            bases=[i for i,x in enumerate(names) if 'BASE' in x or 'NETO' in x]
            taxes=[i for i,x in enumerate(names) if 'IMPUESTO' in x or 'IMPORTE IVA' in x or x.strip()=='IVA']
            if not (rates and bases and taxes):continue
            for row in rows[h+1:]:
                try:
                    raw_rate=str(row[rates[0]] or '').replace('%','').replace(',','.').strip()
                    if raw_rate not in ('0','2.5','5','10.5','21','27'):continue
                    base=number(str(row[bases[0]]));tax=number(str(row[taxes[0]]))
                    vat_lines.append(dict(rate=raw_rate,base=base,amount=tax,record={'source':table.get('source','Tabla PDF'),'page':table.get('page',1)}))
                except (ValueError,ValidationError,IndexError):continue
            break
        # Explicit item discount column, only if there is no summary discount.
        if not discounts:
            for h,raw_header in enumerate(rows[:200]):
                header=[normalized(str(x or '')) for x in raw_header]
                columns=[i for i,x in enumerate(header) if ('IMP' in x and 'BONIF' in x) or x in ('DESCUENTO','BONIFICACION')]
                if not columns:continue
                vals=[];incomplete=False
                column=columns[0];end=next((i for i in range(column+1,len(header)) if header[i].strip()),len(header))
                quantities=[i for i,label in enumerate(header) if 'CANTIDAD' in label]
                for row in rows[h+1:]:
                    if not any(row):continue
                    row_text=normalized(' '.join(str(cell or '') for cell in row))
                    if re.search(r'IMPORTE (?:TOTAL|OTROS)|SUB\s*TOTAL\s*:',row_text):break
                    raw=''.join(str(cell or '').strip() for cell in row[column:end])
                    if not raw and quantities and not str(row[quantities[0]] or '').strip():continue
                    if not raw and not re.search(r'\d',row_text):continue
                    try:
                        val=Decimal(number(raw))
                        vals.append(val)
                    except (ValueError,ValidationError,IndexError):
                        if vals:incomplete=True;break
                if vals and not incomplete:offer('discount',sum(vals),{'source':'Tabla PDF','page':table.get('page',1)},'inferred','Suma de descuentos explícitos por renglón')
                break
    seen=[]
    for value,record in unassigned:
        if value not in [v for v,r in seen]:seen.append((value,record))
    if len(seen)==2:
        for key,(value,record) in zip(('issuer_cuit','receiver_cuit'),seen):
            if key not in candidates:offer(key,value,record,'inferred','Posición en encabezado/contraparte; confirmar CUIT')
    elif len(seen)==1:
        if 'issuer_cuit' not in candidates:offer('issuer_cuit',seen[0][0],seen[0][1],'inferred','CUIT único en el archivo; confirmar contraparte')
    if discounts:
        grouped={}
        for label,val,record in discounts:grouped.setdefault(label,[]).append((val,record))
        if all(len({v for v,r in group})==1 for group in grouped.values()):
            offer('discount',sum((Decimal(group[0][0]) for group in grouped.values()),Decimal(0)),discounts[0][2],'inferred' if len(grouped)>1 else 'found','Bonificación + descuento' if len(grouped)>1 else '')
        else:issue('discount_conflict','Los descuentos se contradicen.','discount')
    # Dedupe same tax row extracted both from text and a table, but not differing bases.
    unique={}
    for row in vat_lines:
        key=(row['rate'],row['amount'])
        if key not in unique or 'base' in row:unique[key]=row
    vat_rows=list(unique.values())
    if vat_rows:
        by_rate={}
        for row in vat_rows:by_rate.setdefault(row['rate'],[]).append(row)
        if any(len(rows)>1 for rows in by_rate.values()):issue('vat_conflict','Hay importes de IVA contradictorios para una alícuota.','vat')
        else:offer('vat',sum((Decimal(row['amount']) for row in vat_rows),Decimal(0)),vat_rows[0]['record'],'inferred' if len(vat_rows)>1 else 'found','Suma de alícuotas' if len(vat_rows)>1 else '')
        for row in vat_rows:
            if 'base' in row and abs(Decimal(row['base'])*Decimal(row['rate'])/100-Decimal(row['amount']))>Decimal('.02'):
                issue('vat_math','Una alícuota no coincide con su base e importe.','vat','error')
    for key,found in candidates.items():
        unique_values={str(Decimal(x['value'])) if key in AMOUNTS or key in ('_subtotal','_exempt','_untaxed','exchange_rate') else x['value'] for x in found}
        if len(unique_values)==1:
            best=max(found,key=lambda x:(x['kind']=='found',x.get('confidence',100)))
            fields[key]=best;values[key]=best['value']
        else:issue('conflict_'+key,'Hay valores distintos de '+LABELS.get(key,'importe')+'.',key,'error')
    if 'net' not in values and '_subtotal' in values:
        # Subtotal can be before or after discount. Resolve only against the invoice equation.
        subtotal=Decimal(values['_subtotal']);disc=Decimal(values['discount']) if 'discount' in values else None
        if disc is not None and all(k in values for k in ('vat','taxes','total')):
            after=Decimal(values['total'])-Decimal(values['vat'])-Decimal(values['taxes'])
            if abs(subtotal-disc-after)<=Decimal('.02'):values['net']=str(subtotal)
            elif abs(subtotal-after)<=Decimal('.02'):values['net']=str(subtotal+disc)
            if 'net' in values:fields['net']=dict(fields['_subtotal'],value=values['net'],kind='inferred',detail='Subtotal contrastado con descuento e impuestos')
        elif not disc:
            values['net']=str(subtotal);fields['net']=dict(fields['_subtotal'],value=values['net'],kind='inferred',detail='Subtotal propuesto como neto; confirmar descuentos')
    if 'net' in values and Decimal(values.get('discount','0'))>0 and 'NETO ANTES DE DESCUENTO' not in full:
        if all(k in values for k in ('vat','taxes','total')):
            current=Decimal(values['net']);target=Decimal(values['total'])-Decimal(values['vat'])-Decimal(values['taxes'])
            if current==target:
                values['net']=str(current+Decimal(values['discount']));fields['net']=dict(fields['net'],value=values['net'],kind='inferred',detail='Neto posterior al descuento + descuento explícito')
            elif abs(current-Decimal(values['discount'])-target)>Decimal('.02'):issue('net_discount','Confirmá si el neto incluye el descuento.','net','error')
        else:issue('net_discount','Confirmá que el neto sea anterior al descuento.','net')
    # Mathematically unique missing component, never fill several unknowns with zeros.
    missing=[k for k in AMOUNTS if k not in values]
    if len(missing)==1 and not any(x['severity']=='error' for x in issues):
        key=missing[0];sign={'net':1,'discount':-1,'vat':1,'taxes':1,'total':-1}
        val=-sum((Decimal(values[k])*sign[k] for k in AMOUNTS if k!=key),Decimal(0))/sign[key]
        if val>=0:
            values[key]=str(val.quantize(Decimal('.01')));fields[key]=dict(value=values[key],kind='inferred',source='Conciliación',detail='Único importe faltante en neto − descuento + IVA + tributos = total',confidence=0,page=0)
    if all(k in values for k in AMOUNTS):
        delta=Decimal(values['net'])-Decimal(values['discount'])+Decimal(values['vat'])+Decimal(values['taxes'])-Decimal(values['total'])
        if delta!=0:issue('totals_mismatch','Los importes no concilian con el total.','total','error')
    if values.get('currency')=='ARS' and 'exchange_rate' not in values:
        values['exchange_rate']='1';fields['exchange_rate']=dict(value='1',kind='inferred',source='Moneda ARS',detail='Un peso equivale a un peso',page=0,confidence=100)
    if 'currency' in values and 'exchange_rate' in values:
        try:rate(values['currency'],values['exchange_rate'])
        except ValidationError:
            issue('rate_invalid','La cotización contradice la moneda.','exchange_rate','error');values.pop('exchange_rate');fields.pop('exchange_rate')
    net_breakdown = {name: values[key] for key, name in (('_exempt', 'exempt'), ('_untaxed', 'untaxed')) if key in values}
    for key in list(values):
        if key.startswith('_'):values.pop(key);fields.pop(key,None)
    return dict(values=values,fields=fields,issues=issues,net_breakdown=net_breakdown,vat_breakdown=[{k:v for k,v in row.items() if k!='record'} for row in vat_rows])
