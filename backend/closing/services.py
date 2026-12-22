"""Fiscal workpapers and bank matching share the existing document and movement ledger."""
import calendar,hashlib,json,uuid
from datetime import date,timedelta
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from administration import services as ledger
from administration.models import Document,Movement,Operation
from accounting.models import JournalEntry
from .models import Period,FiscalDetail,TaxAdjustment,OfficialBatch,OfficialRow,Statement,BankLine,Match,Event

ZERO=Decimal('0.00')
RATES={Decimal('0'):'0003',Decimal('10.5'):'0004',Decimal('21'):'0005',Decimal('27'):'0006',Decimal('5'):'0008',Decimal('2.5'):'0009'}
TAXES=('vat_perception','national','gross_income','municipal','internal','other')

def money(value):
    try:
        number=Decimal(str(value))
        if not number.is_finite() or number.as_tuple().exponent < -2 or abs(number)>=Decimal('10000000000000'):raise ValueError()
        return number.quantize(Decimal('.01'))
    except (ValueError,InvalidOperation,TypeError):raise ValidationError('Importe ausente o inválido; use hasta dos decimales.')

def permission(user,code='manage_tax'):
    if not user or not user.is_active or not user.has_perm('closing.'+code):raise PermissionDenied('Tu perfil no permite realizar esta operación contable.')

def bounds(month):return month.replace(day=1),month.replace(day=calendar.monthrange(month.year,month.month)[1])
def audit(user,action,target,**detail):Event.objects.create(actor=user,action=action,target=str(target),detail=json.loads(json.dumps(detail,default=str)))
def company_lock(company_id):
    from organization.models import Company
    Company.objects.select_for_update().get(pk=company_id)
def locked(period):
    p=Period.objects.select_for_update().get(pk=period.pk)
    if p.state=='closed':raise ValidationError('El período está cerrado. Requiere reapertura autorizada con motivo.')
    return p

def guard_operation(company_id,day):
    """Called inside every NEW ledger operation transaction, after the company lock."""
    p=Period.objects.select_for_update().filter(company_id=company_id,month=day.replace(day=1)).first()
    if p and p.state=='closed':raise ValidationError('El período contable está cerrado; no admite nuevas operaciones.')

def documents(period):
    start,end=bounds(period.month)
    return Document.objects.filter(company=period.company,operation__date__range=(start,end)).select_related('operation__business_unit','supplier','customer','fiscal')

@transaction.atomic
def classify(*,user,period,document,exempt,untaxed,vat_lines,taxes,computable,source):
    permission(user);company_lock(period.company_id);p=locked(period)
    d=Document.objects.select_for_update().get(pk=document.pk)
    if d.company_id!=p.company_id or d.operation.date.replace(day=1)!=p.month:raise ValidationError('El comprobante no pertenece a esta empresa y mes.')
    ex,un,cf=map(money,(exempt,untaxed,computable));lines=[]
    if min(ex,un,cf)<0 or not source.strip():raise ValidationError('Complete la evidencia y los importes sin valores negativos.')
    if not isinstance(vat_lines,list) or not isinstance(taxes,dict) or set(taxes)!=set(TAXES):raise ValidationError('Complete todas las categorías tributarias, incluso los ceros confirmados.')
    seen=set()
    for row in vat_lines:
        try:r=Decimal(str(row['rate']));net=money(row['net']);vat=money(row['vat'])
        except (KeyError,TypeError,InvalidOperation):raise ValidationError('Alícuota incompleta.')
        if r not in RATES or r in seen or min(net,vat)<0 or abs(ledger.base(net*r/100)-vat)>Decimal('.01'):raise ValidationError('Neto e IVA por alícuota no coinciden. No se infieren ceros.')
        seen.add(r);lines.append(dict(rate=str(r),net=str(net),vat=str(vat)))
    values={k:money(v) for k,v in taxes.items()}
    if min(values.values())<0 or sum(values.values(),ZERO)!=d.taxes:raise ValidationError('Los tributos desglosados no coinciden con el comprobante.')
    if sum((money(x['net']) for x in lines),ZERO)+ex+un!=d.net-d.discount or sum((money(x['vat']) for x in lines),ZERO)!=d.vat:raise ValidationError('La apertura fiscal no coincide con neto, descuento e IVA del documento.')
    if cf>d.vat or (d.flow=='sale' and cf!=0) or (d.letter=='C' and (lines or cf)):raise ValidationError('Crédito fiscal o alícuotas incompatibles con el comprobante.')
    old=FiscalDetail.objects.filter(document=d).first()
    if old and old.adjustment_id:raise ValidationError('La clasificación tiene un ajuste contabilizado: requiere reversión documentada antes de corregirla.')
    detail,_=FiscalDetail.objects.update_or_create(document=d,defaults=dict(period=p,exempt=ex,untaxed=un,vat_lines=lines,taxes={k:str(v) for k,v in values.items()},computable=cf,source=source.strip(),reviewed_by=user))
    p.state='open';p.approved_digest='';p.save(update_fields=['state','approved_digest'])
    audit(user,'fiscal_classified',d.pk,period=p.pk,lines=lines,computable=cf,taxes=values,source=source)
    return detail

@transaction.atomic
def post_noncomputable(*,user,detail):
    permission(user,'approve_close');company_lock(detail.period.company_id);locked(detail.period)
    detail=FiscalDetail.objects.select_for_update().select_related('document__operation').get(pk=detail.pk)
    if detail.adjustment_id:return detail.adjustment
    d=detail.document
    if d.flow!='purchase' or detail.computable==d.vat:raise ValidationError('No hay IVA no computable para reclasificar.')
    op,_=ledger.operation('tax_reclassification',uuid.uuid5(uuid.NAMESPACE_URL,'v13-noncomputable-'+str(detail.pk)),user,d.operation.date,d.operation.business_unit,d.operation.cost_center,{'fiscal_detail':detail.pk,'computable':detail.computable})
    value=ledger.base((d.vat-detail.computable)*d.exchange_rate)
    lines=[(ledger.standard('EXP'),value,0),(ledger.standard('VAT_IN'),0,value)]
    if d.document_type=='credit':lines=[(a,c,b) for a,b,c in lines]
    ledger.post(op,lines,'Reclasificación IVA no computable · '+str(d));detail.adjustment=op;detail.save(update_fields=['adjustment'])
    audit(user,'noncomputable_posted',detail.pk,operation=op.pk);return op

@transaction.atomic
def add_adjustment(*,user,period,kind,day,amount,reference,reason):
    permission(user,'approve_close');company_lock(period.company_id);p=locked(period)
    amount=money(amount)
    if kind not in dict(TaxAdjustment._meta.get_field('kind').choices) or amount<=0 or not reference.strip() or not reason.strip():raise ValidationError('Complete tipo, certificado/referencia, importe y fundamento del ajuste.')
    # Conservative default: no cross-period tax timing is presumed.
    if day.replace(day=1)!=p.month:raise ValidationError('El certificado debe corresponder al período. Las excepciones de cómputo requieren validación profesional específica.')
    if TaxAdjustment.objects.filter(period=p,kind=kind,reference=reference.strip()).exists():raise ValidationError('El certificado o ajuste ya fue registrado.')
    row=TaxAdjustment.objects.create(period=p,kind=kind,date=day,amount=amount,reference=reference.strip(),reason=reason.strip(),actor=user)
    p.state='open';p.save(update_fields=['state']);audit(user,'tax_workpaper_adjustment',p.pk,adjustment=row.pk,kind=kind,amount=amount,reason=reason);return row

def position(period):
    debit=ZERO;credit=ZERO;perceptions=ZERO;pending=[];rows=[];units={}
    for d in documents(period).order_by('operation__date','pk'):
        sign=-1 if d.document_type=='credit' else 1;fx=d.exchange_rate
        try:f=d.fiscal
        except FiscalDetail.DoesNotExist:pending.append(f'{d}: falta apertura fiscal revisada');rows.append((d,None));continue
        rows.append((d,f));vat=ledger.base(d.vat*fx)*sign
        if d.flow=='sale':debit+=vat
        else:
            credit+=ledger.base(f.computable*fx)*sign
            perceptions+=ledger.base(money(f.taxes['vat_perception'])*fx)*sign
            if f.computable<d.vat and not f.adjustment_id:pending.append(f'{d}: falta aprobar reclasificación de IVA no computable')
        name=d.operation.business_unit.name
        unit=units.setdefault(name,{'purchase':ZERO,'sale':ZERO});unit[d.flow]+=ledger.base(d.total*fx)*sign
    adjustments={k:ZERO for k,_ in TaxAdjustment._meta.get_field('kind').choices}
    for a in period.adjustments.all():adjustments[a.kind]+=a.amount
    debit+=adjustments['debit'];credit+=adjustments['credit']
    technical_opening=period.technical_opening;free_opening=period.freely_available_opening
    if technical_opening is None or free_opening is None:pending.append('Confirme por separado los saldos anteriores técnico y de libre disponibilidad, incluso si son cero.')
    else:
        if min(technical_opening,free_opening)<0:pending.append('Los saldos anteriores no pueden ser negativos.')
        if adjustments['free_use']>free_opening:pending.append('Los usos superan el saldo de libre disponibilidad anterior.')
    net=debit-credit-(technical_opening or ZERO)
    available=(free_opening or ZERO)-adjustments['free_use']+perceptions+adjustments['retention']+adjustments['perception']+adjustments['payment']
    # Retentions/perceptions do not reduce the technical credit carryforward.
    result=dict(debit=debit,credit=credit,technical_due=max(net,ZERO),technical_carry=max(-net,ZERO),direct_credits=available,payable=max(max(net,ZERO)-available,ZERO),free_carry=max(available-max(net,ZERO),ZERO))
    return dict(result=result,pending=pending,rows=rows,units=units)

def identity(d):
    codes={'A':{'invoice':1,'debit':2,'credit':3},'B':{'invoice':6,'debit':7,'credit':8},'C':{'invoice':11,'debit':12,'credit':13},'M':{'invoice':51,'debit':52,'credit':53}}
    return f'{d.issuer_cuit}|{d.receiver_cuit}|{codes[d.letter][d.document_type]}|{d.point_of_sale}|{d.number}'

def official_differences(period):
    docs={identity(d):d for d in documents(period)};official={};issues=[]
    for row in OfficialRow.objects.filter(batch__period=period).select_related('batch'):
        if row.identity in official:issues.append(('Duplicado entre archivos ARCA',row.identity))
        official[row.identity]=row
    for key,row in official.items():
        d=docs.get(key)
        if not d:issues.append(('Falta en ERP',key))
        elif (d.total,d.currency,d.operation.date,d.flow)!=(row.total,row.currency,row.date,row.batch.flow):issues.append(('Diferencia de importe, moneda, fecha o circuito',key))
    for key in docs.keys()-official.keys():issues.append(('No encontrado en ARCA',key))
    return issues

def period_digest(period):
    payload={'position':position(period)['result'],'documents':[(d.pk,d.total,d.vat,d.operation.journal_id,getattr(d,'fiscal',None).pk if hasattr(d,'fiscal') else None, str(d.fiscal.reviewed_at) if hasattr(d,'fiscal') else '') for d in documents(period)],'adjustments':list(period.adjustments.values_list('pk','kind','amount')),'official':list(OfficialRow.objects.filter(batch__period=period).values_list('identity','total','currency')),'balances':[period.technical_opening,period.freely_available_opening]}
    return hashlib.sha256(json.dumps(payload,default=str,sort_keys=True).encode()).hexdigest()

@transaction.atomic
def transition(*,user,period,state,reason=''):
    permission(user,'approve_close' if state in ('approved','closed','open') else 'manage_tax')
    company_lock(period.company_id);p=Period.objects.select_for_update().get(pk=period.pk)
    if state=='open':
        if not reason.strip():raise ValidationError('La reapertura requiere un motivo.')
        p.state='open';p.approved_digest='';p.closed_at=None
    else:
        allowed={'review':'open','approved':'review','closed':'approved'}
        if state not in allowed or p.state!=allowed[state]:raise ValidationError('Primero prepare, revise y apruebe el período, en ese orden.')
        work=position(p);issues=list(work['pending'])
        if not p.official_batches.exists():issues.append('Falta importar información ARCA para la comparación.')
        issues += [x[0]+' · '+x[1] for x in official_differences(p)]
        if state=='closed':
            if p.approved_digest!=period_digest(p):issues.append('Hubo cambios después de la aprobación: vuelva a revisar.')
            start,end=bounds(p.month)
            for account in p.company.financialaccount_set.filter(active=True,account_type='bank'):
                if not Statement.objects.filter(account=account,start__lte=start,end__gte=end,closed_at__isnull=False).exists():issues.append('Falta conciliación bancaria cerrada: '+account.name)
            if any(not e.balanced for e in JournalEntry.objects.filter(company=p.company,date__range=(start,end),posted=True)):issues.append('Hay asientos desbalanceados.')
        if issues:raise ValidationError(issues)
        p.state=state;p.reviewed_by=user
        if state=='approved':p.approved_digest=period_digest(p)
        if state=='closed':p.closed_at=timezone.now();p.snapshot=json.loads(json.dumps(work['result'],default=str))
    p.save();audit(user,'period_'+state,p.pk,reason=reason);return p

def candidates(line):
    query=Movement.objects.filter(account=line.statement.account,amount=line.amount,bank_match__isnull=True,operation__date__range=(line.date-timedelta(days=3),line.date+timedelta(days=3))).select_related('operation')
    return list(query)

def exact_reference(movement):
    details=movement.operation.details
    if isinstance(details,dict):return str(details.get('reference','')).strip().upper()
    if isinstance(details,list) and movement.operation.kind in ('payment','collection'):return str(details[-1]).strip().upper()
    return ''

@transaction.atomic
def match(*,user,line,movement,automatic=False):
    permission(user);s=Statement.objects.select_for_update().get(pk=line.statement_id)
    if s.closed_at:raise ValidationError('La conciliación está cerrada.')
    line=BankLine.objects.select_for_update().get(pk=line.pk);movement=Movement.objects.select_for_update().select_related('operation').get(pk=movement.pk)
    if Match.objects.filter(line=line,movement=movement).exists():return line.match
    if Match.objects.filter(line=line).exists() or Match.objects.filter(movement=movement).exists():raise ValidationError('El movimiento ya está conciliado.')
    if movement.account_id!=s.account_id or movement.amount!=line.amount or not movement.operation.journal_id or not movement.operation.journal.balanced:raise ValidationError('La cuenta, moneda, importe o asiento no coincide.')
    if abs((movement.operation.date-line.date).days)>3:raise ValidationError('Las fechas difieren más de tres días. Revise antes de conciliar.')
    if automatic and (not line.reference or exact_reference(movement)!=line.reference.upper() or movement.operation.date!=line.date):raise ValidationError('Solo se automatizan coincidencias exactas de referencia, fecha e importe.')
    row=Match.objects.create(line=line,movement=movement,actor=user,automatic=automatic);audit(user,'bank_matched',line.pk,movement=movement.pk,automatic=automatic);return row

@transaction.atomic
def auto_match(*,user,statement):
    permission(user);s=Statement.objects.select_for_update().get(pk=statement.pk)
    if s.closed_at:raise ValidationError('La conciliación está cerrada.')
    count=0
    for line in s.lines.filter(match__isnull=True):
        possible=[m for m in candidates(line) if line.reference and exact_reference(m)==line.reference.upper() and m.operation.date==line.date]
        # One candidate must have exactly one competing bank line as well.
        competing=s.lines.filter(match__isnull=True,date=line.date,amount=line.amount,reference=line.reference).count()
        if len(possible)==1 and competing==1:match(user=user,line=line,movement=possible[0],automatic=True);count+=1
    return count

@transaction.atomic
def unmatch(*,user,line,reason):
    permission(user,'approve_close');s=Statement.objects.select_for_update().get(pk=line.statement_id)
    if s.closed_at or not reason.strip():raise ValidationError('Reabra la conciliación y explique el motivo.')
    row=Match.objects.select_for_update().get(line=line);audit(user,'bank_match_reversed',line.pk,movement=row.movement_id,reason=reason);row.delete()

def bank_report(statement):
    total=statement.lines.aggregate(s=Sum('amount'))['s'] or ZERO
    pending=list(statement.lines.filter(match__isnull=True))
    movements=Movement.objects.filter(account=statement.account,operation__date__range=(statement.start,statement.end))
    missing=list(movements.filter(bank_match__isnull=True))
    opening=Movement.objects.filter(account=statement.account,operation__date__lt=statement.start).aggregate(s=Sum('amount'))['s'] or ZERO
    book=opening+(movements.aggregate(s=Sum('amount'))['s'] or ZERO)
    return dict(total=total,pending=pending,missing=missing,book=book,opening=opening,difference=statement.closing-book,arithmetic=statement.closing-statement.opening-total)

@transaction.atomic
def close_bank(*,user,statement,reopen_reason=''):
    permission(user,'approve_close');company_lock(statement.account.company_id);s=Statement.objects.select_for_update().get(pk=statement.pk)
    if reopen_reason.strip():
        guard_operation(s.account.company_id,s.start);s.closed_at=None;s.closed_by=None;s.save();audit(user,'bank_reopened',s.pk,reason=reopen_reason);return s
    if s.closed_at:return s
    report=bank_report(s)
    if report['pending'] or report['missing'] or report['difference'] or report['arithmetic'] or report['opening']!=s.opening:raise ValidationError('No se puede cerrar: hay partidas pendientes o diferencias de saldo. Revise la conciliación.')
    s.closed_at=timezone.now();s.closed_by=user;s.save();audit(user,'bank_closed',s.pk,book=report['book']);return s

@transaction.atomic
def approve_bank_proposal(*,user,proposal):
    permission(user,'approve_close')
    from .models import BankProposal
    from organization.models import Company
    Company.objects.select_for_update().get(pk=proposal.line.statement.account.company_id)
    s=Statement.objects.select_for_update().get(pk=proposal.line.statement_id)
    p=BankProposal.objects.select_for_update(of=('self',)).select_related('line','counterpart','center__business_unit').get(pk=proposal.pk)
    if p.operation_id:return p.operation
    if s.closed_at or hasattr(p.line,'match'):raise ValidationError('El movimiento ya está conciliado o el extracto está cerrado.')
    a=p.counterpart
    if not a.active or not a.imputable or a.code.startswith(('1.1.10.','1.1.05','2.1.01','2.1.02','2.1.04','1.1.04','2.1.03')):raise ValidationError('La contrapartida exige un circuito específico. El IVA se valida con su comprobante; no se presume por un cargo bancario.')
    if p.center.business_unit.company_id!=s.account.company_id or not p.reason.strip():raise ValidationError('Centro de costo o fundamento inválido.')
    fx=ledger.rate(s.account.currency,p.exchange_rate);value=ledger.base(abs(p.line.amount)*fx)
    op,_=ledger.operation('bank_adjustment',uuid.uuid5(uuid.NAMESPACE_URL,'v13-bank-proposal-'+str(p.pk)),user,p.line.date,p.center.business_unit,p.center,{'line':p.line_id,'account':a.pk,'reason':p.reason,'fx':fx})
    account=ledger.financial_check(s.account,op,s.account.currency)
    ledger.leg(op,account,p.line.amount)
    lines=[(ledger.cash_account(account),value,0),(a,0,value)] if p.line.amount>0 else [(a,value,0),(ledger.cash_account(account),0,value)]
    ledger.post(op,lines,'Ajuste bancario aprobado · '+p.reason)
    p.operation=op;p.approved_by=user;p.save(update_fields=['operation','approved_by'])
    match(user=user,line=p.line,movement=op.movements.get());audit(user,'bank_adjustment_approved',p.pk,operation=op.pk);return op
