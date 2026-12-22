"""Presentation-only queries for 1.1. Accounting writes remain in the validated services."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from django.db.models import Q
from django.shortcuts import render, get_object_or_404
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from treasury.models import FinancialAccount
from organization.models import Company, BusinessUnit, CostCenter
from .models import Document, InboxItem, Settlement, Operation, Cheque
from .views import access, scope, page, service_form, KIND_NAMES, METHOD_NAMES
from . import forms, services

ZERO = Decimal('0')


def navigation(request):
    name = request.resolver_match.url_name if request.resolver_match else ''
    flow = request.GET.get('flow', '')
    specs = [
        ('Trabajo diario', [('dashboard_v1','Panel general','grid',''),
                           ('inbox_list_v1','Revisión de comprobantes','scan',''),
                           ('documents','Compras y proveedores','inbox','?flow=purchase'),
                           ('documents','Ventas y clientes','outbox','?flow=sale'),
                           ('settlements_v11','Pagos y cobranzas','arrows','')]),
        ('Gestión', [('treasury_v1','Tesorería','wallet',''),
                     ('movements','Movimientos','arrows',''),('cheques','Cheques y eCheq','wallet',''),
                     ('suppliers_v1','Proveedores','building',''),
                     ('customers_v1','Clientes','users','')]),
        ('Contabilidad', [('accountant','Espacio de la contadora','book',''),('journal_v1','Libro diario','book',''),
                         ('ledger','Mayor y saldos','chart',''),
                         ('accounts_v1','Plan de cuentas','list',''),
                         ('operations','Trazabilidad','route','')]),
        ('Informes y cierres', [('bank_import','Importar extracto bancario','wallet','')]),
        ('Configuración', [('business_units','Unidades de negocio','building','')]),
    ]
    from mobile.business_access import business_menu
    from mobile.permissions import route_allowed
    sections = dict(specs)
    for section, label, route, _ in business_menu():
        sections.setdefault(section, []).append((route, label, 'list', ''))
    groups = []
    for title, links in sections.items():
        items = []
        for route, label, icon, query in links:
            active = name == route and (route != 'documents' or query == '?flow=' + flow)
            if name in ('inbox_create','inbox_review_v1') and route == 'inbox_list_v1': active = True
            if name == 'settlement_create' and route == 'settlements_v11': active = True
            if name in ('business_unit_create','business_unit_edit','business_unit_status') and route == 'business_units': active = True
            if request.user.is_authenticated and route_allowed(request.user,route):
                try:
                    url = reverse(route) + query
                except NoReverseMatch:
                    continue
                items.append(dict(label=label, icon=icon, url=url, active=active))
        if items:groups.append(dict(title=title, items=items))
    cancel_routes = {'document_create':'documents', 'settlement_create':'settlements_v11',
                     'supplier_create_v1':'suppliers_v1','supplier_edit_v1':'suppliers_v1',
                     'customer_create_v1':'customers_v1','customer_edit_v1':'customers_v1',
                     'financial_create':'treasury_v1','transfer_create':'treasury_v1',
                     'opening_create':'treasury_v1','clearing_create':'cheques',
                     'account_create_v1':'accounts_v1','manual_create':'journal_v1',
                     'inbox_create':'inbox_list_v1','inbox_review_v1':'inbox_list_v1'}
    return dict(nav_groups=groups, current_route=name,
                filter_dimensions=name in ('documents','journal_v1','ledger','operations','movements','settlements_v11'),
                cancel_url=reverse(cancel_routes.get(name,'dashboard_v1')),
                today=timezone.localdate())


def document_query():
    return Document.objects.select_related('operation__company','operation__business_unit',
            'operation__cost_center','supplier','customer','related_document').prefetch_related('settlements','notes')


def decorate(doc, today=None):
    today = today or timezone.localdate()
    paid = sum((s.amount for s in doc.settlements.all()), ZERO)
    credited = sum((n.total for n in doc.notes.all() if n.document_type == 'credit'), ZERO)
    balance = ZERO if doc.document_type == 'credit' else doc.total - paid - credited
    if doc.document_type == 'credit': status, tone = 'Nota de crédito', 'neutral'
    elif balance <= 0: status, tone = ('Pagado' if doc.flow == 'purchase' else 'Cobrado'), 'success'
    elif paid or credited: status, tone = 'Parcial', 'info'
    else: status, tone = 'Pendiente', 'warning'
    days = (doc.due_date - today).days
    if balance > 0 and days < 0: due, due_tone = 'Vencido', 'danger'
    elif balance > 0 and days <= 7: due, due_tone = ('Vence hoy' if days == 0 else 'Próximo a vencer'), 'warning'
    else: due, due_tone = '', 'neutral'
    doc.ui = dict(paid=paid, credited=credited, balance=balance, status=status,
                  tone=tone, due=due, due_tone=due_tone, days=days,
                  progress=min(100, max(0, int((paid+credited)/doc.total*100))))
    return doc


def currency_totals(docs, flow):
    totals = defaultdict(lambda: ZERO)
    for d in docs:
        if d.flow == flow and d.ui['balance'] > 0:
            totals[d.currency] += d.ui['balance']
    return [dict(currency=k, amount=v) for k, v in sorted(totals.items())]


@access
def dashboard(request):
    today = timezone.localdate()
    docs = [decorate(d,today) for d in document_query()]
    pending = [d for d in docs if d.ui['balance'] > 0]
    overdue = sorted((d for d in pending if d.due_date < today), key=lambda d:d.due_date)
    upcoming = sorted((d for d in pending if today <= d.due_date <= today+timedelta(days=7)), key=lambda d:d.due_date)
    review_count = InboxItem.objects.filter(document__isnull=True).count()
    accounts = list(FinancialAccount.objects.select_related('company').all())
    cash = defaultdict(lambda: dict(total=ZERO, banks=ZERO, cash=ZERO, wallets=ZERO))
    for account in accounts:
        account.ui_balance = account.ledger_balance
        cash[account.currency]['total'] += account.ui_balance
        key = {'bank':'banks','cash':'cash'}.get(account.account_type,'wallets')
        cash[account.currency][key] += account.ui_balance
    units = []
    for unit in BusinessUnit.objects.select_related('company').all():
        unit_docs = [d for d in docs if d.operation.business_unit_id == unit.pk]
        sales = sum((d.base_total * (-1 if d.document_type=='credit' else 1) for d in unit_docs if d.flow=='sale'),ZERO)
        purchases = sum((d.base_total * (-1 if d.document_type=='credit' else 1) for d in unit_docs if d.flow=='purchase'),ZERO)
        units.append(dict(unit=unit, sales=sales, purchases=purchases))
    scale = max([max(u['sales'],u['purchases'],ZERO) for u in units] or [ZERO])
    for u in units:
        u['sales_width'] = int(max(ZERO,u['sales'])/scale*100) if scale else 0
        u['purchase_width'] = int(max(ZERO,u['purchases'])/scale*100) if scale else 0
    cheque_count = Cheque.objects.filter(status='delivered',due_date__lte=today+timedelta(days=7)).count()
    return render(request,'administration/dashboard.html', dict(
        title='Panel general', subtitle='Una mirada clara a la gestión de tu empresa.',
        cash=[dict(currency=k,**v) for k,v in sorted(cash.items())], accounts=accounts,
        payable=currency_totals(docs,'purchase'), receivable=currency_totals(docs,'sale'),
        overdue=overdue, upcoming=upcoming, review_count=review_count, units=units,
        due_documents=sorted(overdue+upcoming,key=lambda d:d.due_date)[:6],
        negative_accounts=sum(a.ui_balance<0 for a in accounts), cheque_count=cheque_count))


@access
def documents(request):
    qs = scope(request,document_query())
    flow = request.GET.get('flow','')
    if flow in ('purchase','sale'): qs=qs.filter(flow=flow)
    q=request.GET.get('q','').strip()
    if q:
        digits=''.join(x for x in q if x.isdigit())
        query=Q(party_name__icontains=q)
        if digits: query |= Q(issuer_cuit__icontains=digits)|Q(receiver_cuit__icontains=digits)
        qs=qs.filter(query)
    docs=[decorate(d) for d in qs]
    state=request.GET.get('state','')
    if state=='pending': docs=[d for d in docs if d.ui['balance']>0]
    elif state=='overdue': docs=[d for d in docs if d.ui['due']=='Vencido']
    elif state=='upcoming': docs=[d for d in docs if d.ui['balance']>0 and 0<=d.ui['days']<=7]
    elif state=='partial': docs=[d for d in docs if d.ui['status']=='Parcial']
    elif state=='settled': docs=[d for d in docs if d.document_type!='credit' and d.ui['balance']<=0]
    title={'purchase':'Compras y cuentas por pagar','sale':'Ventas y cuentas por cobrar'}.get(flow,'Comprobantes y cuentas corrientes')
    return render(request,'administration/documents.html',dict(title=title,documents=docs,
        subtitle='Comprobantes, aplicaciones y saldos, en un solo lugar.', flow=flow,
        companies=Company.objects.all(),units=BusinessUnit.objects.all(),centers=CostCenter.objects.all(),
        payable=currency_totals(docs,'purchase'),receivable=currency_totals(docs,'sale')))


@access
def document_detail(request,pk):
    doc=decorate(get_object_or_404(document_query(),pk=pk))
    settlements=list(doc.settlements.select_related('operation__journal','account','cheque').all())
    for item in settlements: item.method_label=METHOD_NAMES.get(item.method,item.method)
    receipt = getattr(doc, 'inboxitem', None)
    evidence = None
    if receipt and (receipt.created_by_id == request.user.pk or request.user.has_perm('mobile.view_all_receipts')):
        from .pdf_suggestions import LABELS
        revisions = list(receipt.revisions.select_related('actor').order_by('pk'))
        read = next((entry.payload.get('initial', {}) for entry in revisions if entry.action == 'reading'), {})
        final = next((entry.payload for entry in reversed(revisions) if entry.action == 'confirmed'), {})
        values = final.get('values', {})
        evidence = dict(item=receipt, revisions=revisions, reason=values.get('correction_reason'),
                        differences=[(label, read.get(key), values.get(key)) for key, label in LABELS.items()
                                     if key in read and key in values and str(read[key]) != str(values[key])],
                        detail=final.get('fiscal_breakdown'))
    return render(request,'administration/document_detail.html',dict(title=str(doc),doc=doc,receipt_evidence=evidence,
        subtitle=doc.get_flow_display()+' · '+doc.operation.business_unit.name,
        settlements=settlements,related_notes=list(doc.notes.select_related('operation').all()),
        operation=doc.operation))


@access
def treasury(request):
    accounts=FinancialAccount.objects.select_related('company').all()
    company=request.GET.get('company','')
    if company.isdecimal(): accounts=accounts.filter(company_id=int(company))
    totals=defaultdict(lambda:ZERO)
    values=[]
    for a in accounts:
        a.ui_balance=a.ledger_balance;totals[a.currency]+=a.ui_balance;values.append(a)
    return render(request,'administration/treasury.html',dict(title='Tesorería',
        subtitle='Disponibilidades de cajas y bancos, por cuenta y moneda.',accounts=values,
        totals=[dict(currency=k,amount=v) for k,v in sorted(totals.items())],companies=Company.objects.all()))


@access
def settlements(request):
    kind=request.GET.get('kind','')
    qs=scope(request,Settlement.objects.select_related('operation__company','operation__business_unit',
             'document','account','operation__journal'))
    if kind in ('payment','collection'): qs=qs.filter(operation__kind=kind)
    rows=[dict(cells=[s.operation.date,KIND_NAMES.get(s.operation.kind,s.operation.kind),
            s.document.party_name,str(s.document),s.account.currency,s.amount,s.fees,s.interest,
            s.account.name,METHOD_NAMES.get(s.method,s.method)],
            url=reverse('document_detail',args=[s.document_id])) for s in qs.order_by('-id')]
    return page(request,'Pagos y cobranzas',['Fecha','Operación','Contraparte','Comprobante','Moneda',
            'Capital aplicado','Comisiones','Intereses','Cuenta','Medio'],rows,
            [('Registrar pago',reverse('documents')+'?flow=purchase&state=pending'),
             ('Registrar cobranza',reverse('documents')+'?flow=sale&state=pending')],
            subtitle='Seleccioná un comprobante con saldo para registrar su pago o cobranza.',
            filter_kind='settlements')


@access
def settlement_create(request):
    selected=request.GET.get('document','')
    doc=Document.objects.filter(pk=int(selected)).first() if selected.isdecimal() else None
    title=('Registrar pago a proveedor' if doc.flow=='purchase' else 'Registrar cobranza') if doc else 'Registrar pago / cobranza'
    return service_form(request,title,forms.SettlementForm,services.settle,
                        'administration.add_settlement',{'document':selected})


@access
def inbox_list(request):
    items=InboxItem.objects.select_related('document','created_by').order_by('-id')
    selected=request.GET.get('state','')
    if selected=='review': items=items.filter(document__isnull=True)
    elif selected=='posted': items=items.filter(document__isnull=False)
    return render(request,'administration/inbox.html',dict(title='Revisión de comprobantes',
        subtitle='Revisá los datos del PDF o QR antes de contabilizar. Nada se registra automáticamente.',
        items=items,pending_count=InboxItem.objects.filter(document__isnull=True).count()))


@access
def operations(request):
    qs=scope(request,Operation.objects.select_related('company','business_unit','cost_center','journal','created_by'),prefix='')
    selected=request.GET.get('operation','')
    if selected.isdecimal(): qs=qs.filter(pk=int(selected))
    rows=[dict(cells=[o.date,o.journal.number,KIND_NAMES.get(o.kind,o.kind),o.company.legal_name,
          o.business_unit.name,o.cost_center.name,o.created_by.username,str(o.key)],
          url=reverse('journal_detail_v1',args=[o.journal_id])) for o in qs]
    return page(request,'Operaciones y trazabilidad',['Fecha','Asiento','Operación','Empresa','Unidad','Centro','Usuario','Referencia única'],rows,
                subtitle='Cada registro vincula su origen, responsable y asiento contable.')
