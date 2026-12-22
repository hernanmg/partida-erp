import uuid
from functools import wraps
from decimal import Decimal
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, DatabaseError, transaction
from django.db.models import Q,Sum
from django.http import HttpResponseForbidden,FileResponse,JsonResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.urls import reverse
from django.utils import timezone
from accounting.models import Account, JournalEntry, JournalLine
from treasury.models import FinancialAccount
from suppliers.models import Supplier
from sales.models import Customer
from organization.models import Company,BusinessUnit,CostCenter
from .models import Document,Operation,Cheque,Movement,InboxItem
from . import forms,services
from .inbox import analyze,validate_review
KIND_NAMES={'document':'Comprobante','payment':'Pago a proveedor','collection':'Cobranza','cheque_clearing':'Débito de cheque / eCheq','transfer':'Transferencia','opening':'Fondos iniciales','manual':'Ajuste contable'}
METHOD_NAMES={'cash':'Efectivo','transfer':'Transferencia','own_check':'Cheque físico','own_echeq':'eCheq'}

def access(view):
    @login_required
    @wraps(view)
    def checked(request,*args,**kwargs):
        if not request.user.has_perm('administration.view_operation'):
            return HttpResponseForbidden('Su usuario no tiene acceso al módulo administrativo.')
        return view(request,*args,**kwargs)
    return checked

def scope(request,query,prefix='operation__'):
    for param,field in [('company','company_id'),('unit','business_unit_id'),('center','cost_center_id')]:
        value=request.GET.get(param,'')
        if value.isdecimal(): query=query.filter(**{prefix+field:int(value)})
    after,before=request.GET.get('after',''),request.GET.get('before','')
    from datetime import date
    for value,lookup in [(after,'date__gte'),(before,'date__lte')]:
        try: parsed=date.fromisoformat(value)
        except (ValueError,TypeError): continue
        query=query.filter(**{prefix+lookup:parsed})
    return query

def page(request,title,headers,rows,actions=(),**extra):
    return render(request,'administration/table.html',dict(title=title,headers=headers,rows=rows,actions=actions,
        companies=Company.objects.all(),units=BusinessUnit.objects.all(),centers=CostCenter.objects.all(),**extra))

def error(form,exc):
    form.add_error(None,'; '.join(exc.messages) if isinstance(exc,ValidationError) else 'El registro ya existe o la operación viola una restricción. No se aplicaron cambios.')

def service_form(request,title,form_class,service,permission,initial=None):
    if not request.user.has_perm(permission): return HttpResponseForbidden('Operación no autorizada.')
    form=form_class(request.POST if request.method=='POST' else None,initial=initial)
    if request.method=='POST' and form.is_valid():
        try:
            op=service(user=request.user,**form.cleaned_data)
            messages.success(request,'Operación registrada y contabilizada correctamente.')
            return redirect('operations')
        except (ValidationError,DatabaseError) as exc: error(form,exc)
    return render(request,'administration/form.html',{'title':title,'form':form})

@access
def dashboard(request):
    docs=scope(request,Document.objects.select_related('operation__business_unit','operation__company','supplier','customer'))
    rows=[]
    for unit in BusinessUnit.objects.all():
        values=docs.filter(operation__business_unit=unit)
        totals={flow:sum((d.base_total*(-1 if d.document_type=='credit' else 1) for d in values if d.flow==flow),Decimal('0')) for flow in ('purchase','sale')}
        rows.append({'cells':[unit.company.legal_name,unit.name,totals['sale'],totals['purchase']]})
    overdue=[d for d in docs if d.balance>0 and d.due_date<timezone.localdate()]
    return page(request,'Panel de gestión — demostración', ['Empresa','Unidad','Ventas registradas ARS','Compras registradas ARS'],rows,
        explanation='Importes de comprobantes con impuestos y notas, convertidos a ARS a su cotización original. Son volúmenes registrados: no representan rentabilidad. Los saldos de caja se consultan por cuenta y moneda.',
        notice=f'Comprobantes vencidos con saldo: {len(overdue)}. Datos ficticios, sin conexión bancaria o fiscal.')

@access
def documents(request):
    qs=scope(request,Document.objects.select_related('operation__company','operation__business_unit','supplier','customer'))
    if request.GET.get('flow') in ('purchase','sale'): qs=qs.filter(flow=request.GET['flow'])
    q=request.GET.get('q','').strip()
    if q: qs=qs.filter(Q(party_name__icontains=q)|Q(issuer_cuit__icontains=q)|Q(receiver_cuit__icontains=q))
    selected=list(qs)
    if request.GET.get('state')=='pending': selected=[d for d in selected if d.balance>0]
    if request.GET.get('state')=='overdue': selected=[d for d in selected if d.balance>0 and d.due_date<timezone.localdate()]
    rows=[{'cells':[d.operation.date,d.operation.company.legal_name,d.operation.business_unit.name,d.get_flow_display(),str(d),d.party_name,d.currency,d.total,d.balance,d.due_date], 'url':reverse('document_detail',args=[d.pk])} for d in selected]
    return page(request,'Comprobantes y cuentas corrientes',['Fecha','Empresa','Unidad','Circuito','Comprobante','Contraparte','Moneda','Total','Pendiente','Vencimiento'],rows,[('Nuevo comprobante',reverse('document_create')),('PDF / QR',reverse('inbox_create'))])

@access
def document_create(request,inbox_id=None):
    if not request.user.has_perm('administration.add_document'): return HttpResponseForbidden('Operación no autorizada.')
    item=InboxItem.objects.filter(pk=inbox_id).first() if inbox_id else None
    if inbox_id and item is None:
        from .receipt_preview import moved
        link=moved.get(str(inbox_id))
        if link and link['user_id']==request.user.pk:return redirect('receipt_preview',token=link['token'])
        item=get_object_or_404(InboxItem,pk=inbox_id)
    if item and item.document_id: return redirect('document_detail',pk=item.document_id)
    if item and request.method=='POST' and request.POST.get('receipt_action')=='verify_only':
        from .receipt_preview_views import from_inbox
        return from_inbox(request,item)
    if item and request.method=='POST' and request.POST.get('receipt_action') in ('choose_source','reread'):
        from .receipt_identity import demo_receiver_mismatch
        from .receipt_workflow import preserve_reading
        with transaction.atomic():
            original = InboxItem.objects.select_for_update().get(pk=item.pk)
            if not demo_receiver_mismatch(original.suggestions) and not getattr(getattr(original, 'envelope', None), 'expires_at', None):
                preserve_reading(original, request.user)
    if item and request.method=='POST' and request.POST.get('receipt_action')=='choose_source':
        if not item.file or not item.suggestions.get('conflicts'):return HttpResponseForbidden('No hay diferencias entre fuentes para resolver.')
        choice=forms.ReceiptSourceForm(request.POST)
        if choice.is_valid():
            selected=dict(source=choice.cleaned_data['receipt_source'],reason=choice.cleaned_data['receipt_reason'],by=request.user.pk,at=timezone.now().isoformat())
            analyze(item,source_choice=selected)
        else:messages.error(request,'Elegí PDF o QR e indicá un motivo de al menos 5 caracteres.')
        return redirect('inbox_review_v1',inbox_id=item.pk)
    if item and request.method=='POST' and request.POST.get('receipt_action')=='reread':
        password_form=forms.PDFPasswordForm(request.POST)
        if password_form.is_valid():
            analyze(item,password=password_form.cleaned_data['pdf_password'])
            return redirect('inbox_review_v1',inbox_id=item.pk)
        messages.error(request,'La contraseña no puede superar 256 caracteres.')
        return redirect('inbox_review_v1',inbox_id=item.pk)
    from .receipt_workflow import (
        ReceiptForm, check_revision, create_supplier, initial_values, preserve_confirmation,
        save_draft, supplier_by_cuit, supplier_fields,
    )
    from .receipt_identity import demo_receiver_mismatch, validate_form as validate_fiscal_form
    from .pdf_suggestions import LABELS

    flow = request.GET.get('flow', 'purchase')
    initial = dict(flow=flow, currency='ARS', exchange_rate=1, document_type='invoice')
    if item:
        initial.update({key: None for key in LABELS})
    initial = initial_values(item, initial)
    data = request.POST if request.method == 'POST' else None
    form = ReceiptForm(data, initial=initial)
    action = request.POST.get('receipt_action', '') if data is not None else ''
    can_add_supplier = all(request.user.has_perm(perm) for perm in
                           ('mobile.manage_contacts', 'suppliers.add_supplier'))
    supplier_form = supplier_fields(issuer=initial.get('issuer_cuit'))
    existing_supplier = None
    blocked = bool(item and demo_receiver_mismatch(item.suggestions))
    draft_action = action in ('save_draft', 'create_supplier', 'link_supplier')
    if draft_action and data is not None:
        if blocked:
            return HttpResponseForbidden('La identidad del receptor está fuera de la demostración.')
        if action != 'save_draft' and not can_add_supplier:
            return HttpResponseForbidden('Tu perfil no puede administrar proveedores.')
        if action != 'save_draft' and data.get('flow') != 'purchase':
            return HttpResponseForbidden('Esta opción corresponde a facturas de compra.')
        try:
            with transaction.atomic():
                if item:
                    item = InboxItem.objects.select_for_update().get(pk=item.pk)
                    if item.document_id:
                        return redirect('document_detail', pk=item.document_id)
                    check_revision(item, data)
                supplier = None
                if action != 'save_draft':
                    supplier_form = supplier_fields(data)
                    existing_supplier = supplier_by_cuit(data.get('new_supplier-cuit'))
                    if action == 'create_supplier' and not existing_supplier:
                        supplier = create_supplier(supplier_form, request.user)
                        existing_supplier = supplier_by_cuit(data.get('new_supplier-cuit'))
                    if action == 'link_supplier' and existing_supplier and existing_supplier.active:
                        supplier = existing_supplier
                    if action == 'link_supplier' and not supplier:
                        supplier_form.is_valid()
                        supplier_form.add_error(None, 'No se encontró un proveedor activo con ese CUIT.')
                item = save_draft(item, request.user, form, supplier=supplier,
                                  action='supplier_link' if supplier else 'draft')
            if action == 'save_draft' or supplier:
                messages.success(request, 'Borrador guardado. Podés continuarlo desde la bandeja.' if not supplier else
                                 'Proveedor seleccionado. Los datos de la factura se conservaron.')
                return redirect('inbox_review_v1', inbox_id=item.pk)
            # Display supplier errors on the persisted draft URL. On this response,
            # all invoice inputs and the draft revision are already restored.
            form = ReceiptForm(initial=initial_values(item, {'flow': 'purchase'}))
        except (ValidationError, DatabaseError) as exc:
            error(form, exc)
    elif data is not None:
        if action not in ('', 'confirm'):
            return HttpResponseForbidden('Acción de recepción desconocida.')
        if blocked:
            return HttpResponseForbidden('La identidad del receptor está fuera de la demostración.')
        if form.is_valid() and validate_fiscal_form(form):
            try:
                with transaction.atomic():
                    if item:
                        item = InboxItem.objects.select_for_update().get(pk=item.pk)
                        if item.document_id:
                            return redirect('document_detail', pk=item.document_id)
                        check_revision(item, data)
                        validate_review(item, form.cleaned_data)
                    doc = services.record_document(user=request.user, **form.service_data())
                    if item:
                        item.document = doc
                        item.save(update_fields=['document'])
                    else:
                        item, created = InboxItem.objects.get_or_create(document=doc, defaults={'created_by': request.user})
                        if not created:
                            return redirect('document_detail', pk=doc.pk)
                    preserve_confirmation(item, request.user, form)
                messages.success(request, 'Comprobante revisado y contabilizado.')
                return redirect('document_detail', pk=doc.pk)
            except (ValidationError, DatabaseError) as exc:
                error(form, exc)
    return render(request, 'administration/form.html', {
        'title': 'Revisar factura' if item else 'Cargar comprobante manualmente',
        'form': form, 'receipt_entry': True, 'receipt_item': item,
        'receipt_review': item.suggestions if item else None,
        'accounting_blocked': blocked,
        'receipt_read_only': blocked,
        'notice': 'El comprobante pertenece a otra identidad. Podés consultar la lectura temporal.' if blocked else None,
        'supplier_form': supplier_form if can_add_supplier and flow != 'sale' and not blocked else None,
        'existing_supplier': existing_supplier,
        'source_url': reverse('inbox_file', args=[item.pk]) if item and item.file else None,
    })

@access
def document_detail(request,pk):
    doc=get_object_or_404(Document,pk=pk)
    rows=[{'cells':[s.operation.date,METHOD_NAMES.get(s.method,s.method),s.amount,s.fees,s.interest,s.account.name], 'url':reverse('journal_detail_v1',args=[s.operation.journal_id])} for s in doc.settlements.select_related('operation','account')]
    rows += [{'cells':[n.operation.date,'Nota de crédito',n.total,0,0,str(n)],'url':reverse('document_detail',args=[n.pk])} for n in doc.notes.filter(document_type='credit').select_related('operation')]
    actions=[('Ver asiento',reverse('journal_detail_v1',args=[doc.operation.journal_id]))]
    if doc.balance>0: actions.append(('Registrar pago / cobro',reverse('settlement_create')+'?document='+str(doc.pk)))
    return page(request,str(doc),['Fecha','Aplicación','Capital','Comisiones','Intereses','Cuenta / nota'],rows,actions,
        explanation=f'{doc.party_name} · {doc.currency} · Total {doc.total} · Aplicado {doc.paid} · Notas de crédito {doc.credited} · Pendiente {doc.balance} · Vence {doc.due_date}. Neto {doc.net} − descuento {doc.discount} + IVA {doc.vat} + otros {doc.taxes}. Cotización {doc.exchange_rate}.')

@access
def settlement_create(request): return service_form(request,'Registrar pago / cobranza',forms.SettlementForm,services.settle,'administration.add_settlement',{'document':request.GET.get('document')})
@access
def transfer_create(request): return service_form(request,'Transferencia entre cuentas',forms.TransferForm,services.transfer,'administration.add_movement')
@access
def opening_create(request): return service_form(request,'Fondos iniciales de demostración',forms.OpeningForm,services.opening,'administration.add_movement')
@access
def clearing_create(request): return service_form(request,'Registrar débito de cheque / eCheq',forms.ClearingForm,services.clear_cheque,'administration.change_cheque')

@access
def operations(request):
    qs=scope(request,Operation.objects.select_related('company','business_unit','cost_center','journal','created_by'),prefix='')
    rows=[{'cells':[o.date,o.journal.number,KIND_NAMES.get(o.kind,o.kind),o.company.legal_name,o.business_unit.name,o.cost_center.name,o.created_by.username,str(o.key)],'url':reverse('journal_detail_v1',args=[o.journal_id])} for o in qs]
    return page(request,'Operaciones y trazabilidad',['Fecha','Asiento','Operación','Empresa','Unidad','Centro','Usuario','Referencia única'],rows)

@access
def treasury(request):
    accounts=FinancialAccount.objects.select_related('company')
    company=request.GET.get('company','')
    if company.isdecimal(): accounts=accounts.filter(company_id=int(company))
    rows=[{'cells':[a.company.legal_name,a.name,a.get_account_type_display(),a.currency,a.ledger_balance,a.overdraft_limit]} for a in accounts]
    return page(request,'Cajas y bancos',['Empresa','Cuenta','Tipo','Moneda','Saldo disponible','Descubierto autorizado'],rows,
        [('Nueva cuenta',reverse('financial_create')),('Fondos iniciales',reverse('opening_create')),('Transferir',reverse('transfer_create')),('Movimientos',reverse('movements')),('Cheques / eCheq',reverse('cheques'))],explanation='Saldos por cuenta y moneda, incluidos gastos e intereses. Los cheques entregados se muestran como obligaciones hasta registrar su débito.')

@access
def movements(request):
    qs=scope(request,Movement.objects.select_related('operation__company','account'))
    rows=[{'cells':[m.operation.date,m.operation.company.legal_name,m.account.name,m.account.currency,m.amount,KIND_NAMES.get(m.operation.kind,m.operation.kind)], 'url':reverse('journal_detail_v1',args=[m.operation.journal_id])} for m in qs.order_by('-id')]
    return page(request,'Movimientos financieros',['Fecha','Empresa','Cuenta','Moneda','Importe firmado','Operación'],rows)

@access
def cheques(request):
    rows=[{'cells':[c.number,c.get_kind_display(),c.financial_account.company.legal_name,c.financial_account.name,c.financial_account.currency,c.amount,c.due_date,'Debitado' if c.status=='cleared' else 'Entregado; pendiente de débito']} for c in Cheque.objects.select_related('financial_account__company').all()]
    return page(request,'Cheques y eCheq',['Identificación','Tipo','Empresa','Cuenta','Moneda','Capital','Vence','Estado'],rows,[('Registrar débito',reverse('clearing_create'))])

def master(request,kind,pk=None):
    supplier=kind=='supplier';model=Supplier if supplier else Customer;formclass=forms.SupplierForm if supplier else forms.CustomerForm
    if pk or request.path.endswith('/nuevo/'):
        permission=('suppliers.' if supplier else 'sales.')+('change_' if pk else 'add_')+kind
        if not request.user.has_perm(permission): return HttpResponseForbidden('Operación no autorizada.')
        instance=get_object_or_404(model,pk=pk) if pk else None
        form=formclass(request.POST if request.method=='POST' else None,instance=instance)
        if request.method=='POST' and form.is_valid():
            try:
                with transaction.atomic(): form.save()
                return redirect('suppliers_v1' if supplier else 'customers_v1')
            except (ValidationError,DatabaseError) as exc: error(form,exc)
        duplicate = None
        if supplier and request.method == 'POST':
            from .receipt_workflow import supplier_by_cuit
            duplicate = supplier_by_cuit(request.POST.get('cuit'))
            if duplicate and duplicate.pk == pk:
                duplicate = None
        return render(request,'administration/form.html',{'title':('Proveedor' if supplier else 'Cliente'),'form':form,
                       'existing_supplier_url': reverse('supplier_edit_v1', args=[duplicate.pk]) if duplicate else None})
    qs=model.objects.all();q=request.GET.get('q','').strip()
    if q:
        search = Q(business_name__icontains=q)
        if supplier:
            search |= Q(trade_name__icontains=q)
        digits = ''.join(x for x in q if x.isdigit())
        if digits and all(x.isdigit() or x in ' -' for x in q):
            search |= Q(cuit__icontains=digits) | Q(cuit__icontains=q)
        qs = qs.filter(search)
    edit='supplier_edit_v1' if supplier else 'customer_edit_v1'
    return page(request,'Proveedores' if supplier else 'Clientes',['Nombre','CUIT','Correo','Activo'],[{'cells':[p.business_name,p.cuit,p.email,p.active],'url':reverse(edit,args=[p.pk])} for p in qs],[('Nuevo',reverse('supplier_create_v1' if supplier else 'customer_create_v1'))])
@access
def suppliers(request,pk=None):
    from .supplier_pages import directory
    return directory(request, pk)
@access
def customers(request,pk=None): return master(request,'customer',pk)

@access
def financial_create(request):
    if not request.user.has_perm('treasury.add_financialaccount'): return HttpResponseForbidden('Operación no autorizada.')
    form=forms.FinancialForm(request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid():
        form.save();return redirect('treasury_v1')
    return render(request,'administration/form.html',{'title':'Nueva caja / banco','form':form})

@access
def accounts(request):
    return page(request,'Plan de cuentas',['Código','Nombre','Tipo','Imputable','Activa'],[{'cells':[a.code,a.name,a.get_account_type_display(),a.imputable,a.active]} for a in Account.objects.all()],[('Nueva cuenta',reverse('account_create_v1'))])
@access
def account_create(request):
    if not request.user.has_perm('accounting.add_account'): return HttpResponseForbidden('Operación no autorizada.')
    form=forms.AccountForm(request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid(): form.save();return redirect('accounts_v1')
    return render(request,'administration/form.html',{'title':'Nueva cuenta contable','form':form})

@access
def journal(request):
    qs=scope(request,JournalEntry.objects.filter(posted=True).select_related('company','business_unit','cost_center'),prefix='')
    return page(request,'Libro diario',['Número','Fecha','Empresa','Unidad','Centro','Concepto','Debe ARS','Haber ARS'],[{'cells':[e.number,e.date,e.company.legal_name,e.business_unit.name,e.cost_center.name,e.description,e.debit_total,e.credit_total],'url':reverse('journal_detail_v1',args=[e.pk])} for e in qs],[('Asiento de ajuste',reverse('manual_create')),('Mayor / sumas y saldos',reverse('ledger'))])
@access
def journal_detail(request,pk):
    entry=get_object_or_404(JournalEntry,pk=pk,posted=True)
    op=Operation.objects.get(journal=entry);extra=''
    if op.kind=='cheque_clearing' and op.details:
        cheque=op.cleared_cheque
        extra=f" Cheque {cheque.number} · {cheque.financial_account.currency} · Comisiones {op.details['fees']} · Intereses {op.details['interest']} · Cotización ARS {op.details['exchange_rate']}."
    return page(request,f'Asiento {entry.number} — contabilizado',['Cuenta','Detalle','Debe ARS','Haber ARS'],[{'cells':[str(l.account),l.detail,l.debit,l.credit]} for l in entry.lines.select_related('account')],explanation=f'{entry.date} · {entry.company.legal_name} · {entry.business_unit.name} · {entry.cost_center.name} · {entry.description}. Debe {entry.debit_total} = Haber {entry.credit_total}. Este asiento no se modifica ni se elimina.'+extra)

@access
def ledger(request):
    entries=scope(request,JournalEntry.objects.filter(posted=True),prefix='')
    qs=JournalLine.objects.filter(entry__in=entries).select_related('account','entry').order_by('entry__date','entry__number','id')
    selected=request.GET.get('account','')
    if selected.isdecimal():
        qs=qs.filter(account_id=int(selected));running=Decimal('0');rows=[]
        for l in qs:
            running+=l.debit-l.credit
            rows.append({'cells':[l.entry.date,l.entry.number,str(l.account),l.debit,l.credit,running],'url':reverse('journal_detail_v1',args=[l.entry_id])})
        return page(request,'Mayor contable del período (ARS)',['Fecha','Asiento','Cuenta','Debe','Haber','Saldo del período'],rows,accounts=Account.objects.all())
    rows=[];total_d=total_c=Decimal('0')
    for a in Account.objects.all():
        sums=qs.filter(account=a).aggregate(d=Sum('debit'),c=Sum('credit'));d=sums['d'] or 0;c=sums['c'] or 0
        total_d+=d;total_c+=c
        if d or c: rows.append({'cells':[a.code,a.name,d,c,d-c],'url':reverse('ledger')+'?'+request.GET.urlencode()+('&' if request.GET else '')+'account='+str(a.pk)})
    return page(request,'Sumas y saldos (ARS)',['Código','Cuenta','Debe','Haber','Saldo'],rows,accounts=Account.objects.all(),explanation=f'Total Debe {total_d} · Total Haber {total_c}. Los filtros delimitan el período; el mayor muestra su acumulado dentro del período seleccionado.')

@access
def manual_create(request):
    if not request.user.has_perm('accounting.add_journalentry'): return HttpResponseForbidden('Operación no autorizada.')
    form=forms.ManualForm(request.POST if request.method=='POST' else None)
    lines=forms.Lines(request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid() and lines.is_valid():
        try:
            values=[(f['account'].pk,f['debit'],f['credit']) for f in lines.cleaned_data if f]
            services.manual(user=request.user,lines=values,**form.cleaned_data)
            return redirect('journal_v1')
        except (ValidationError,DatabaseError) as exc: error(form,exc)
    return render(request,'administration/form.html',{'title':'Asiento de ajuste en ARS','form':form,'lines':lines,'notice':'Las cuentas de bancos, clientes, proveedores y cheques solo se actualizan desde sus circuitos. No se permite modificar asientos anteriores.'})

@access
def inbox_list(request):
    rows=[{'cells':[i.created_at,'Contabilizado' if i.document_id else 'Pendiente de revisión',i.warnings],'url':reverse('document_detail',args=[i.document_id]) if i.document_id else reverse('inbox_review_v1',args=[i.pk])} for i in InboxItem.objects.all().order_by('-id')]
    return page(request,'Revisión de PDF y QR',['Recepción','Estado','Observaciones'],rows,[('Cargar',reverse('inbox_create'))])
@access
def inbox_create(request):
    if not request.user.has_perm('administration.add_document'): return HttpResponseForbidden('Operación no autorizada.')
    form=forms.UploadForm(request.POST if request.method=='POST' else None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        if request.POST.get('receipt_mode')=='verify':
            from .receipt_preview_views import begin
            return begin(request,form)
        if request.POST.get('receipt_mode')!='verify':
            from .receipt_preview import analyze_bytes,create as create_preview
            from .receipt_identity import demo_receiver_mismatch
            upload=form.cleaned_data.get('file');raw=upload.read() if upload else b''
            if upload:upload.seek(0)
            metadata=analyze_bytes(raw,form.cleaned_data.get('qr',''),form.cleaned_data.get('pdf_password',''))
            if demo_receiver_mismatch(metadata):
                token=create_preview(request.user,raw,form.cleaned_data.get('qr',''),filename=upload.name if upload else '',metadata=metadata)
                messages.warning(request,'Los CUIT no corresponden a los registros de demostración. Se abrió únicamente una prueba de lectura, sin guardar una recepción contable.')
                return redirect('receipt_preview',token=token)
        item=form.save(commit=False)
        item.created_by=request.user
        item.save()
        from .inbox import apply_reading
        apply_reading(item, metadata)
        return redirect('inbox_review_v1',inbox_id=item.pk)
    mode='accounting' if request.GET.get('mode')=='accounting' or request.POST.get('receipt_mode')=='accounting' else 'verify'
    return render(request,'administration/inbox_upload_v2.html',{'title':'Verificar lectura de comprobante' if mode=='verify' else 'Recibir comprobante para contabilizar','form':form,'receipt_mode':mode})

@access
def inbox_decode_qr(request):
    if not (request.user.has_perm('administration.add_document') or request.user.has_perm('mobile.receive_receipt')):return HttpResponseForbidden('Operación no autorizada.')
    if request.method!='POST':return JsonResponse({'error':'Usá el lector de QR del formulario.'},status=405)
    from .qr_status import inspect_codes
    codes=[];detection={}
    if request.POST.get('raws'):
        import json
        try:
            codes=json.loads(request.POST['raws'])
            if not isinstance(codes,list) or not 1<=len(codes)<=16 or any(not isinstance(raw,str) or not 0<len(raw)<=16384 for raw in codes):raise ValueError()
        except Exception:return JsonResponse({'error':'La lista de QR no tiene un formato válido.'},status=400)
    elif request.POST.get('raw'):
        raw=request.POST['raw']
        if len(raw)>16384:return JsonResponse({'error':'El contenido del QR es demasiado extenso.'},status=400)
        codes=[raw]
    else:
        upload=request.FILES.get('image')
        if not upload or upload.size>10*1024*1024:return JsonResponse({'error':'Cargá una imagen del QR de hasta 10 MB.','stage':'file'},status=400)
        from .receipt_runtime import image
        result=image(upload.read())
        if result.get('error'):return JsonResponse({'error':result['error'],'stage':'file'},status=400)
        codes=result.get('qr_codes',[]);detection=result.get('qr_detection',{})
    diagnostic,valid=inspect_codes(codes,detection)
    if len(valid)==1:
        raw,values=next(iter(valid.values()))
        return JsonResponse({'raw':raw,'valid':True,'values':values,'qr_diagnostic':diagnostic})
    return JsonResponse({'error':diagnostic['message'],'stage':diagnostic['stage'],'qr_diagnostic':diagnostic},status=409 if len(valid)>1 else 400)


def demo_access(request):
    from django.contrib.auth import get_user_model
    from django.conf import settings
    if request.META.get('REMOTE_ADDR') not in ('127.0.0.1','::1') or not getattr(settings,'ERP_SYNTHETIC_DEMO',False): return HttpResponseForbidden()
    try:
        data=signing.loads(request.GET.get('ticket',''),salt='local-demo',max_age=60)
        if not cache.add('demo-ticket:'+data['nonce'],True,120): return HttpResponseForbidden()
        username=data.get('user','propietario_demo')
        if username not in ('propietario_demo','administracion_demo','recepcion_demo','revision_demo','tesoreria_demo','consulta_demo','contadora_demo','asistente_contable_demo'): return HttpResponseForbidden()
        user=get_user_model().objects.get(username=username,is_active=True)
        login(request,user,backend='django.contrib.auth.backends.ModelBackend')
    except (signing.BadSignature,KeyError,get_user_model().DoesNotExist): return HttpResponseForbidden()
    return redirect('home_v13')

@access
def inbox_file(request,pk):
    item=get_object_or_404(InboxItem,pk=pk)
    if not item.file: return HttpResponseForbidden('No hay PDF adjunto.')
    response=FileResponse(item.file.open('rb'),content_type='application/pdf')
    response['Content-Disposition']='inline; filename="comprobante-en-revision.pdf"'
    response['X-Content-Type-Options']='nosniff'
    return response

def local_health(request):
    from django.conf import settings
    from django.db import connection
    if request.META.get('REMOTE_ADDR') not in ('127.0.0.1','::1') or not settings.ERP_SYNTHETIC_DEMO: return HttpResponseForbidden()
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database(),inet_server_port()')
        actual=cursor.fetchone()
    return JsonResponse({'version':'1.3.0-demo','isolated':actual==('ia_erp_administrativo_demo_v13',55435)})


