"""Local, strict imports. No credentials or uploads to third parties."""
import csv,hashlib,io,json,re,zipfile
from datetime import datetime,date
from decimal import Decimal,InvalidOperation
from pathlib import Path
from django.core.exceptions import ValidationError
from django.db import transaction
from administration.validation import cuit
from administration.models import Document
from .models import Statement,BankLine,OfficialBatch,OfficialRow
from .services import permission,locked,money,audit,bounds

def numeric(value,separator=','):
    s=str(value).strip().replace('\u00a0','').replace(' ','').replace('$','')
    negative=s.startswith('(') and s.endswith(')')
    if negative:s=s[1:-1]
    if separator==',':s=s.replace('.','').replace(',','.')
    else:s=s.replace(',','')
    result=money(s)
    return -result if negative else result

def rows(data,filename,allow_empty=False):
    if not data or len(data)>10*1024*1024:raise ValidationError('El archivo debe contener datos y pesar como máximo 10 MB.')
    ext=Path(filename).suffix.lower()
    if ext=='.csv':
        try:text=data.decode('utf-8-sig')
        except UnicodeDecodeError:text=data.decode('cp1252')
        try:delimiter=csv.Sniffer().sniff(text[:8192],delimiters=';,\t').delimiter
        except csv.Error:raise ValidationError('No se pudo identificar la tabla CSV. Use encabezados y separadores consistentes.')
        reader=csv.DictReader(io.StringIO(text),delimiter=delimiter)
        if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames):raise ValidationError('Encabezados ausentes o duplicados.')
        result=list(reader)
        if any(None in row or None in row.values() for row in result):raise ValidationError('Hay filas con columnas incompletas o sobrantes.')
    elif ext=='.xlsx':
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(x.file_size for x in z.infolist())>40*1024*1024:raise ValidationError('La planilla descomprimida excede el límite seguro.')
        from openpyxl import load_workbook
        book=load_workbook(io.BytesIO(data),read_only=True,data_only=False)
        try:
            if len(book.worksheets)!=1:raise ValidationError('Use un archivo con una única hoja para evitar omitir movimientos.')
            table=list(book.active.iter_rows(values_only=True))
            if any(isinstance(v,str) and v.startswith('=') for row in table for v in row):raise ValidationError('La importación no acepta fórmulas. Guarde los resultados como valores.')
            heads=[str(x).strip() for x in table[0]]
            if len(set(heads))!=len(heads):raise ValidationError('Hay encabezados duplicados.')
            result=[dict(zip(heads,row)) for row in table[1:] if any(v is not None for v in row)]
        finally:book.close()
    elif ext=='.pdf':
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(''):raise ValidationError('El extracto requiere contraseña: utilice una copia accesible legítima.')
        if len(reader.pages)>50:raise ValidationError('El extracto supera 50 páginas.')
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            tables=[table for page in pdf.pages for table in page.extract_tables() if table]
        if not tables:raise ValidationError('El PDF no contiene una tabla confiable. Descargue el extracto CSV o Excel del banco.')
        heads=[str(x or '').strip() for x in tables[0][0]];result=[]
        for table in tables:
            if [str(x or '').strip() for x in table[0]]!=heads:raise ValidationError('Las tablas del PDF tienen estructuras distintas. Use CSV o Excel.')
            for row in table[1:]:
                if len(row)!=len(heads) or any(x is None or '\n' in str(x) for x in row):raise ValidationError('El PDF tiene celdas ambiguas o partidas partidas entre líneas. Use CSV o Excel.')
                result.append(dict(zip(heads,row)))
    else:raise ValidationError('Formato no admitido: utilice CSV, XLSX o un PDF con tabla legible.')
    if (not result and not allow_empty) or len(result)>10000:raise ValidationError('El archivo debe contener entre 1 y 10.000 movimientos, salvo declaración explícita sin movimiento.')
    return result

def day(value,fmt):
    if isinstance(value,datetime):return value.date()
    if isinstance(value,date):return value
    try:return datetime.strptime(str(value).strip(),fmt).date()
    except ValueError:raise ValidationError('Fecha inválida para el formato seleccionado.')

def category(text):
    text=text.lower()
    for word,value in [('iva','bank_vat'),('comisi','fee'),('interés','interest'),('interes','interest'),('débito y crédito','debit_credit_tax'),('ley 25413','debit_credit_tax'),('percep','perception'),('retenc','retention'),('transfer','transfer'),('cheq','check')]:
        if word in text:return value
    return 'pending'

@transaction.atomic
def import_bank(*,user,account,format,data,filename,start,end,opening,closing,no_activity=False):
    permission(user)
    from organization.models import Company
    Company.objects.select_for_update().get(pk=account.company_id)
    opening,closing=map(money,(opening,closing))
    if not account.active or account.account_type!='bank' or start>end:raise ValidationError('Seleccione una cuenta bancaria activa y un intervalo válido.')
    if Statement.objects.filter(account=account,start__lte=end,end__gte=start).exists():raise ValidationError('Ya existe un extracto para este intervalo. Revise la importación anterior para evitar duplicados.')
    from .models import Period
    if Period.objects.filter(company=account.company,state='closed',month__lte=end,month__gte=start.replace(day=1)).exists():raise ValidationError('El intervalo incluye un período contable cerrado.')
    digest=hashlib.sha256(data).hexdigest()
    if Statement.objects.filter(account=account,start=start,end=end,digest=digest).exists():raise ValidationError('Este archivo ya fue importado.')
    mapping=format.mapping
    if not {'date','reference','concept','debit','credit','balance'}.issubset(mapping):raise ValidationError('El formato requiere columnas de fecha, referencia, concepto, débito, crédito y saldo.')
    table=rows(data,filename,allow_empty=no_activity);parsed=[];running=opening
    if no_activity:
        from administration.models import Movement
        if table or opening!=closing or Movement.objects.filter(account=account,operation__date__range=(start,end)).exists():raise ValidationError('La declaración sin movimiento contradice el extracto o el ERP.')
    for index,row in enumerate(table,1):
        try:
            when=day(row[mapping['date']],format.date_format)
            debit=numeric(row[mapping['debit']],format.decimal_separator);credit=numeric(row[mapping['credit']],format.decimal_separator)
            balance=numeric(row[mapping['balance']],format.decimal_separator)
            reference=str(row[mapping['reference']] or '').strip().upper();concept=str(row[mapping['concept']] or '').strip()
        except (KeyError,TypeError,ValidationError) as exc:raise ValidationError(f'Fila {index}: revise las columnas, fecha e importes. {exc}')
        if not start<=when<=end or min(debit,credit)<0 or bool(debit)==bool(credit) or not concept or len(reference)>160 or len(concept)>240:raise ValidationError(f'Fila {index}: fecha, débito/crédito o concepto inválido.')
        if parsed and when<parsed[-1]['date']:raise ValidationError('El extracto debe estar ordenado cronológicamente.')
        amount=credit-debit;running+=amount
        if running!=balance:raise ValidationError(f'Fila {index}: el saldo no coincide con el saldo anterior más créditos menos débitos.')
        parsed.append(dict(index=index,date=when,reference=reference,concept=concept,amount=amount,balance=balance,category=category(concept)))
    if running!=closing:raise ValidationError('El saldo final declarado no coincide con el extracto. No se importó ningún movimiento.')
    statement=Statement.objects.create(account=account,start=start,end=end,opening=opening,closing=closing,digest=digest,imported_by=user)
    BankLine.objects.bulk_create([BankLine(statement=statement,**r) for r in parsed]);audit(user,'statement_imported',statement.pk,digest=digest,rows=len(parsed));return statement

@transaction.atomic
def import_official(*,user,period,flow,data,filename,separator=',',no_activity=False):
    permission(user)
    from organization.models import Company
    Company.objects.select_for_update().get(pk=period.company_id);p=locked(period)
    if flow not in ('purchase','sale'):raise ValidationError('Seleccione Compras o Ventas.')
    digest=hashlib.sha256(data).hexdigest()
    if OfficialBatch.objects.filter(period=p,flow=flow,digest=digest).exists():raise ValidationError('Este archivo ARCA ya fue importado.')
    # Explicit mapping of the normalized downloaded file, never a guess about fiscal identity.
    required={'Fecha','CUIT Emisor','CUIT Receptor','Tipo','Punto de Venta','Numero','Total','Moneda'}
    table=rows(data,filename,allow_empty=no_activity);parsed=[];keys=set()
    if no_activity and (table or Document.objects.filter(company=p.company,flow=flow,operation__date__range=bounds(p.month)).exists()):raise ValidationError('La declaración ARCA sin movimiento contradice el archivo o los comprobantes del ERP.')
    from administration.inbox import TYPES
    for i,row in enumerate(table,1):
        if not required.issubset(row):raise ValidationError('Se requiere el formato de conciliación ARCA indicado en la plantilla descargable. No se interpretan columnas desconocidas.')
        try:
            issuer=cuit(str(row['CUIT Emisor']));receiver=cuit(str(row['CUIT Receptor']));code=int(row['Tipo']);pos=int(row['Punto de Venta']);number=int(row['Numero'])
            when=day(row['Fecha'],'%d/%m/%Y');total=numeric(row['Total'],separator);currency=str(row['Moneda']).strip().upper()
        except (ValidationError,TypeError,ValueError):raise ValidationError(f'ARCA fila {i}: identidad, fecha o importe inválido.')
        if code not in TYPES or pos<1 or number<1 or total<=0 or currency not in ('ARS','USD') or when.replace(day=1)!=p.month or (receiver if flow=='purchase' else issuer)!=p.company.cuit:raise ValidationError(f'ARCA fila {i}: empresa, período, tipo o moneda incompatible.')
        key=f'{issuer}|{receiver}|{code}|{pos}|{number}'
        if key in keys or OfficialRow.objects.filter(batch__period=p,identity=key).exists():raise ValidationError(f'ARCA fila {i}: comprobante duplicado entre archivos.')
        keys.add(key);parsed.append(dict(identity=key,date=when,total=total,currency=currency,raw={str(k):str(v) for k,v in row.items()}))
    batch=OfficialBatch.objects.create(period=p,flow=flow,digest=digest,imported_by=user)
    OfficialRow.objects.bulk_create([OfficialRow(batch=batch,**r) for r in parsed]);p.state='open';p.save(update_fields=['state']);audit(user,'official_imported',p.pk,batch=batch.pk,digest=digest,rows=len(parsed));return batch
