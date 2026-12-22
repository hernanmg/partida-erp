import hashlib
import json
import uuid
from decimal import Decimal, ROUND_HALF_UP
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Sum
from accounting.models import Account, JournalEntry, JournalLine
from organization.models import Company, BusinessUnit, CostCenter
from treasury.models import FinancialAccount
from .models import Operation, Document, Settlement, Movement, Cheque, AuditEvent
from .validation import cuit, money, rate, dimensions

ZERO = Decimal('0')
def base(value): return Decimal(value).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)

def canonical(value):
    # Equal amounts keep the same retry signature even if entered as 121 or 121.00.
    if isinstance(value,bool) or value is None or isinstance(value,str): return value
    if isinstance(value,(int,float,Decimal)):
        number=Decimal(str(value))
        return '0' if number==0 else format(number.normalize(),'f')
    if isinstance(value,dict): return {str(k):canonical(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)): return [canonical(v) for v in value]
    return str(value)

def lock(value):
    # Shared by retries and multiple workers; held until the surrounding transaction ends.
    number = int.from_bytes(hashlib.sha256(str(value).encode()).digest()[:8], 'big', signed=True)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [number])

def operation(kind, key, user, date, unit, center, payload):
    if not user or not user.is_authenticated or not user.is_active:
        raise ValidationError('Se requiere un usuario activo.')
    dimensions(unit,center)
    key = uuid.UUID(str(key))
    payload=canonical(payload)
    fingerprint = hashlib.sha256(json.dumps([kind,str(date),unit.pk,center.pk,payload],sort_keys=True).encode()).hexdigest()
    lock('operation:' + str(key))
    old = Operation.objects.filter(key=key).first()
    if old:
        if old.fingerprint != fingerprint or old.created_by_id != user.pk:
            raise ValidationError('La clave de operación ya se utilizó con otros datos.')
        return old, True
    # Serialize documents, account balances and note applications by legal entity.
    Company.objects.select_for_update().get(pk=unit.company_id)
    # Recheck after the shared company lock: a unit may have just been deactivated.
    dimensions(BusinessUnit.objects.select_related('company').get(pk=unit.pk),
               CostCenter.objects.get(pk=center.pk))
    from closing.services import guard_operation
    guard_operation(unit.company_id,date)
    details=json.loads(json.dumps(payload,sort_keys=True,default=str))
    return Operation.objects.create(key=key,fingerprint=fingerprint,details=details,kind=kind,date=date,company=unit.company,
        business_unit=unit,cost_center=center,created_by=user), False

def account(code, name, kind):
    obj,_ = Account.objects.get_or_create(code=code,defaults={'name':name,'account_type':kind})
    if not obj.active or not obj.imputable or obj.account_type != kind:
        raise ValidationError('Revise la cuenta contable ' + code)
    return obj

def standard(code):
    definitions = {'AP':('2.1.01','Proveedores','liability'), 'AR':('1.1.05','Clientes','asset'),
        'VAT_IN':('1.1.04','IVA crédito fiscal','asset'),'VAT_OUT':('2.1.03','IVA débito fiscal','liability'),
        'EXP':('5.1.01','Compras y gastos','expense'),'SALE':('4.1.01','Ventas','income'),
        'FEE':('5.2.01','Comisiones','expense'),'INT':('5.2.02','Intereses','expense'),
        'FX_LOSS':('5.2.03','Diferencias de cambio negativas','expense'),
        'FX_GAIN':('4.2.01','Diferencias de cambio positivas','income'),
        'CHECK':('2.1.02','Cheques propios a pagar','liability'),
        'ECHEQ':('2.1.04','eCheq propios a pagar','liability'), 'EQUITY':('3.1.01','Contrapartida de apertura pendiente de revisión','equity')}
    return account(*definitions[code])

def cash_account(financial):
    return account(f'1.1.10.{financial.pk}',financial.name,'asset')

def post(op, lines, description):
    if op.journal_id: raise ValidationError('La operación ya tiene asiento.')
    entry = JournalEntry.objects.create(date=op.date,description=description[:240],reference=str(op.key),
        company=op.company,business_unit=op.business_unit,cost_center=op.cost_center)
    for acct,debit,credit in lines:
        debit,credit = base(debit),base(credit)
        if debit or credit:
            JournalLine.objects.create(entry=entry,account=acct,debit=debit,credit=credit,detail=description[:220])
    if entry.lines.count()<2 or entry.debit_total<=0 or not entry.balanced:
        raise ValidationError('El asiento no cumple la partida doble.')
    op.journal=entry
    op.save(update_fields=['journal'])
    JournalEntry.objects.filter(pk=entry.pk,posted=False).update(posted=True)
    entry.posted=True
    AuditEvent.objects.create(operation=op,actor=op.created_by,action=op.kind)
    return op

def financial_check(financial, op, currency):
    financial = FinancialAccount.objects.select_for_update().get(pk=financial.pk)
    if not financial.active or financial.company_id != op.company_id or financial.currency != currency:
        raise ValidationError('Cuenta inactiva, de otra empresa o de otra moneda.')
    return financial

def leg(op, financial, amount):
    amount = money(amount)
    from closing.models import Statement
    if Statement.objects.filter(account=financial,start__lte=op.date,end__gte=op.date,closed_at__isnull=False).exists():
        raise ValidationError('La conciliación bancaria de esa fecha está cerrada; requiere reapertura autorizada.')
    if amount < 0 and financial.ledger_balance + amount < -financial.overdraft_limit:
        raise ValidationError('Saldo insuficiente en la cuenta de origen.')
    if amount: Movement.objects.create(operation=op,account=financial,amount=amount)

@transaction.atomic
def record_document(*,key,user,date,unit,center,flow,document_type,letter,party,point_of_sale,number,due_date,
                    currency='ARS',exchange_rate=1,net=0,discount=0,vat=0,taxes=0,total=0,
                    issuer_cuit='',receiver_cuit='',related_document=None,notes_text='',reviewed=False):
    net,discount,vat,taxes,total = map(money,(net,discount,vat,taxes,total))
    fx=rate(currency,exchange_rate)
    issuer_cuit,receiver_cuit = cuit(issuer_cuit),cuit(receiver_cuit)
    payload=locals().copy()
    payload={k:(v.pk if hasattr(v,'pk') else v) for k,v in payload.items() if k not in ('payload','user','unit','center','key','date')}
    op,repeated=operation('document',key,user,date,unit,center,payload)
    if repeated: return op.document
    if not reviewed: raise ValidationError('La revisión humana del comprobante es obligatoria.')
    if flow not in ('purchase','sale') or document_type not in ('invoice','credit','debit') or letter not in 'ABCM' or len(letter)!=1:
        raise ValidationError('Tipo de comprobante no admitido.')
    if not party.active or party._meta.model_name != ('supplier' if flow=='purchase' else 'customer'):
        raise ValidationError('Contraparte inválida.')
    expected = (cuit(party.cuit),cuit(op.company.cuit)) if flow=='purchase' else (cuit(op.company.cuit),cuit(party.cuit))
    if (issuer_cuit,receiver_cuit) != expected: raise ValidationError('Emisor o receptor no coincide con la empresa y contraparte seleccionadas.')
    if min(net,discount,vat,taxes)<0 or discount>net or total<=0 or net-discount+vat+taxes!=total:
        raise ValidationError('El total debe ser neto menos descuento más IVA y otros impuestos.')
    if letter=='C' and vat: raise ValidationError('No se permite IVA discriminado en comprobantes C.')
    if point_of_sale<=0 or number<=0 or not due_date or due_date<date:
        raise ValidationError('Número, punto de venta o vencimiento inválido.')
    if document_type in ('credit','debit'):
        if not related_document: raise ValidationError('La nota debe vincularse a una factura.')
        target=Document.objects.select_for_update().get(pk=related_document.pk)
        if target.document_type!='invoice' or target.flow!=flow or target.operation.company_id!=op.company_id or target.operation.business_unit_id!=unit.pk or target.operation.cost_center_id!=center.pk or target.currency!=currency or target.party.pk!=party.pk or target.letter!=letter or date<target.operation.date:
            raise ValidationError('La factura vinculada no corresponde a la misma contraparte, empresa, unidad y moneda.')
        if document_type=='credit' and (total>target.balance or fx!=target.exchange_rate):
            raise ValidationError('La nota de crédito supera el saldo o usa una cotización diferente de la factura.')
    duplicate = Document.objects.filter(flow=flow,document_type=document_type,letter=letter,point_of_sale=point_of_sale,number=number,operation__company=op.company)
    duplicate = duplicate.filter(supplier=party) if flow=='purchase' else duplicate
    if duplicate.exists(): raise ValidationError('El comprobante ya está registrado.')
    total_base=base(total*fx)
    if document_type=='credit' and total==target.balance: total_base=target.base_balance
    doc=Document.objects.create(operation=op,company=op.company,party_name=party.business_name,base_total=total_base,flow=flow,document_type=document_type,letter=letter,
        supplier=party if flow=='purchase' else None,customer=party if flow=='sale' else None,
        point_of_sale=point_of_sale,number=number,due_date=due_date,currency=currency,exchange_rate=fx,
        net=net,discount=discount,vat=vat,taxes=taxes,total=total,issuer_cuit=issuer_cuit,
        receiver_cuit=receiver_cuit,related_document=related_document,notes_text=notes_text)
    vat_base=min(base(vat*fx),total_base); net_base=total_base-vat_base
    if flow=='purchase':
        lines=[(standard('EXP'),net_base,0),(standard('VAT_IN'),vat_base,0),(standard('AP'),0,total_base)]
    else:
        lines=[(standard('AR'),total_base,0),(standard('SALE'),0,net_base),(standard('VAT_OUT'),0,vat_base)]
    if document_type=='credit': lines=[(a,c,d) for a,d,c in lines]
    post(op,lines,str(doc))
    return doc

@transaction.atomic
def settle(*,key,user,document,date,amount,account,method='transfer',fees=0,interest=0,exchange_rate=1,cheque_number='',cheque_due_date=None,reference=''):
    amount,fees,interest=map(money,(amount,fees,interest))
    fx=rate(document.currency,exchange_rate)
    reference=reference.strip().upper()
    payload=[document.pk,amount,account.pk,method,fees,interest,fx,cheque_number,str(cheque_due_date),reference]
    op,repeated=operation('payment' if document.flow=='purchase' else 'collection',key,user,date,document.operation.business_unit,document.operation.cost_center,payload)
    if repeated: return op.settlement
    doc=Document.objects.select_for_update().get(pk=document.pk)
    if doc.document_type=='credit' or amount<=0 or amount>doc.balance or min(fees,interest)<0 or date<doc.operation.date:
        raise ValidationError('Importe, saldo, fecha o comprobante no válido para cancelar.')
    account=financial_check(account,op,doc.currency)
    if method not in ('cash','transfer','own_check','own_echeq'):
        raise ValidationError('Medio de pago no soportado.')
    if method=='transfer' and not reference:
        raise ValidationError('Ingrese la referencia bancaria para prevenir transferencias duplicadas.')
    if method=='cash' and account.account_type!='cash': raise ValidationError('Seleccione una caja para efectivo.')
    if method!='cash' and account.account_type!='bank': raise ValidationError('Seleccione una cuenta bancaria.')
    purchase=doc.flow=='purchase'
    if not purchase and (method not in ('cash','transfer') or interest or fees>=amount):
        raise ValidationError('Cobros: efectivo o transferencia; comisiones menores al cobro y sin intereses separados.')
    cheque=None
    if method in ('own_check','own_echeq'):
        if not purchase or not cheque_number.strip() or not cheque_due_date or cheque_due_date<date or fees or interest or fx!=doc.exchange_rate:
            raise ValidationError('Cheque: complete identificación y vencimiento; gastos e intereses se registran al débito.')
        cheque=Cheque.objects.create(financial_account=account,number=cheque_number.strip(),kind=method,due_date=cheque_due_date,amount=amount)
    debt=doc.base_balance if amount==doc.balance else min(base(amount*doc.exchange_rate),doc.base_balance)
    item=Settlement.objects.create(operation=op,document=doc,amount=amount,debt_base=debt,fees=fees,interest=interest,exchange_rate=fx,method=method,account=account,cheque=cheque,reference=reference)
    actual=base(amount*fx)
    fee_base,int_base=base(fees*fx),base(interest*fx)
    if cheque:
        lines=[(standard('AP'),debt,0),(standard('CHECK' if method=='own_check' else 'ECHEQ'),0,debt)]
    elif purchase:
        leg(op,account,-(amount+fees+interest))
        cash_out=base((amount+fees+interest)*fx)
        actual=cash_out-fee_base-int_base
        lines=[(standard('AP'),debt,0),(cash_account(account),0,cash_out),
               (standard('FEE'),fee_base,0),(standard('INT'),int_base,0)]
        difference=actual-debt
        lines.append((standard('FX_LOSS') if difference>0 else standard('FX_GAIN'),max(difference,ZERO),max(-difference,ZERO)))
    else:
        leg(op,account,amount-fees)
        cash_in=base((amount-fees)*fx)
        actual=cash_in+fee_base
        lines=[(cash_account(account),cash_in,0),(standard('FEE'),fee_base,0),(standard('AR'),0,debt)]
        difference=actual-debt
        lines.append((standard('FX_GAIN') if difference>0 else standard('FX_LOSS'),max(-difference,ZERO),max(difference,ZERO)))
    post(op,lines,'Pago a proveedor' if purchase else 'Cobranza de cliente')
    return item

@transaction.atomic
def clear_cheque(*,key,user,cheque,date,fees=0,interest=0,exchange_rate=1):
    original=cheque.settlement
    fees,interest=map(money,(fees,interest))
    fx=rate(original.document.currency,exchange_rate)
    op,repeated=operation('cheque_clearing',key,user,date,original.operation.business_unit,original.operation.cost_center,{'cheque':cheque.pk,'fees':fees,'interest':interest,'exchange_rate':fx})
    if repeated: return op
    cheque=Cheque.objects.select_for_update().get(pk=cheque.pk)
    if cheque.status!='delivered' or date<original.operation.date or min(fees,interest)<0:
        raise ValidationError('Cheque ya debitado, fecha anterior o gastos inválidos.')
    account=financial_check(cheque.financial_account,op,original.document.currency)
    leg(op,account,-(cheque.amount+fees+interest))
    debt=original.debt_base; actual=base(cheque.amount*fx)
    f,i=base(fees*fx),base(interest*fx)
    cash_out=base((cheque.amount+fees+interest)*fx)
    difference=cash_out-f-i-debt
    lines=[(standard('CHECK' if cheque.kind=='own_check' else 'ECHEQ'),debt,0),
           (cash_account(account),0,cash_out),(standard('FEE'),f,0),(standard('INT'),i,0),
           (standard('FX_LOSS') if difference>0 else standard('FX_GAIN'),max(difference,ZERO),max(-difference,ZERO))]
    post(op,lines,'Débito de cheque / eCheq')
    cheque.status='cleared'; cheque.clearing=op; cheque.save(update_fields=['status','clearing'])
    return op

@transaction.atomic
def transfer(*,key,user,date,unit,center,source,destination,amount,fees=0,exchange_rate=1):
    amount,fees=map(money,(amount,fees)); fx=rate(source.currency,exchange_rate)
    op,repeated=operation('transfer',key,user,date,unit,center,{'source':source.pk,'destination':destination.pk,'amount':amount,'fees':fees,'exchange_rate':fx})
    if repeated: return op
    if source.pk==destination.pk or amount<=0 or fees<0: raise ValidationError('Transferencia inválida.')
    source=financial_check(source,op,source.currency); destination=financial_check(destination,op,source.currency)
    leg(op,source,-(amount+fees)); leg(op,destination,amount)
    out=base((amount+fees)*fx);principal=base(amount*fx)
    post(op,[(cash_account(destination),principal,0),(standard('FEE'),out-principal,0),(cash_account(source),0,out)],'Transferencia entre cuentas')
    return op

@transaction.atomic
def opening(*,key,user,date,unit,center,account,amount,exchange_rate=1):
    amount=money(amount); fx=rate(account.currency,exchange_rate)
    op,repeated=operation('opening',key,user,date,unit,center,{'account':account.pk,'amount':amount,'exchange_rate':fx})
    if repeated: return op
    if amount<=0: raise ValidationError('Los fondos iniciales deben ser positivos.')
    account=financial_check(account,op,account.currency)
    leg(op,account,amount)
    post(op,[(cash_account(account),base(amount*fx),0),(standard('EQUITY'),0,base(amount*fx))],'Fondos iniciales (demostración)')
    return op

@transaction.atomic
def manual(*,key,user,date,unit,center,description,lines):
    clean=[(Account.objects.get(pk=a),money(d),money(c)) for a,d,c in lines]
    op,repeated=operation('manual',key,user,date,unit,center,[description,lines])
    if repeated: return op
    # Bank, debt and cheque accounts may only move through their corresponding circuit.
    protected=('1.1.10.','1.1.05','2.1.01','2.1.02','2.1.04')
    if any(a.code.startswith(protected) for a,d,c in clean):
        raise ValidationError('Use los circuitos de compras, ventas o tesorería para cuentas corrientes y financieras.')
    post(op,clean,description)
    return op
