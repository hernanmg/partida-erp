import json
from datetime import date
from decimal import Decimal
from django.shortcuts import render,redirect,get_object_or_404
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction,IntegrityError
from django.http import HttpResponse
from django.views.decorators.http import require_POST
from django.utils import timezone
from mobile.permissions import require
from administration.models import Document,Movement
from . import forms,services as s,imports
from .models import Period,FiscalDetail,Statement,BankLine,BankFormat,BankProposal,Event

def page(request,title,**data):return render(request,'closing/workspace.html',dict(title=title,**data))
def errors(request,exc):
    for text in (exc.messages if isinstance(exc,ValidationError) else ['No se pudo guardar: hay un registro duplicado o una modificación simultánea. Recargue y revise.']):messages.error(request,text)

@require('closing.read_reports')
def workspace(request):
    return page(request,'Espacio de la contadora',mode='home',periods=Period.objects.select_related('company').order_by('-month'),statements=Statement.objects.select_related('account').order_by('-end')[:12],events=Event.objects.select_related('actor').order_by('-id')[:12])

@require('closing.manage_tax')
def start(request):
    form=forms.StartForm(request.POST or None,initial={'month':timezone.localdate().replace(day=1)})
    if request.method=='POST' and form.is_valid():
        try:
            with transaction.atomic():
                from organization.models import Company
                Company.objects.select_for_update().get(pk=form.cleaned_data['company'].pk)
                p,created=Period.objects.get_or_create(company=form.cleaned_data['company'],month=form.cleaned_data['month'],defaults={k:form.cleaned_data[k] for k in ('technical_opening','freely_available_opening')})
                if not created:raise ValidationError('El período ya existe. Ábralo desde el espacio contable.')
                s.audit(request.user,'period_created',p.pk)
            return redirect('tax_period',pk=p.pk)
        except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return page(request,'Preparar un mes contable',mode='form',form=form)

@require('closing.read_reports')
def period(request,pk):
    p=get_object_or_404(Period,pk=pk);work=s.position(p)
    return page(request,'IVA mensual · '+p.month.strftime('%m/%Y'),mode='period',period=p,work=work,differences=s.official_differences(p),adjustments=p.adjustments.all(),events=Event.objects.filter(target=str(p.pk)).order_by('-id')[:15])

@require('closing.manage_tax')
def fiscal(request,pk,doc_id):
    p=get_object_or_404(Period,pk=pk);d=get_object_or_404(s.documents(p),pk=doc_id)
    old=FiscalDetail.objects.filter(document=d).first();initial={};vat=[]
    if old:
        initial=dict(exempt=old.exempt,untaxed=old.untaxed,computable=old.computable,source=old.source,**old.taxes)
        vat=old.vat_lines
    else:
        from administration.models import ReceiptRevision
        captured = ReceiptRevision.objects.filter(inbox__document=d, action='confirmed').order_by('-pk').first()
        detail = captured.payload.get('fiscal_breakdown') if captured else None
        if detail:
            initial = {'exempt': detail['exempt'], 'untaxed': detail['untaxed'], **detail['taxes'],
                       'source': 'Desglose confirmado en recepción. Verificar el crédito computable.'}
            vat = detail['vat_lines']
    # No amount or tax is silently inferred from a missing classification.
    form=forms.FiscalForm(request.POST or None,initial=initial);formset=forms.VATFormSet(request.POST or None,initial=vat,prefix='vat')
    if request.method=='POST' and form.is_valid() and formset.is_valid():
        data=form.cleaned_data
        try:
            s.classify(user=request.user,period=p,document=d,exempt=data['exempt'],untaxed=data['untaxed'],computable=data['computable'],source=data['source'],vat_lines=[{k:str(row[k]) for k in ('rate','net','vat')} for row in formset.cleaned_data if row and not row.get('DELETE')],taxes={k:data[k] for k in s.TAXES})
            messages.success(request,'Apertura fiscal revisada. El comprobante y su asiento original se conservan.');return redirect('tax_period',pk=p.pk)
        except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return page(request,'Revisar apertura fiscal',mode='fiscal',form=form,formset=formset,document=d,period=p)

@require_POST
@require('closing.approve_close')
def noncomputable(request,pk):
    detail=get_object_or_404(FiscalDetail,pk=pk)
    try:s.post_noncomputable(user=request.user,detail=detail);messages.success(request,'Reclasificación contabilizada y vinculada al comprobante.')
    except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return redirect('tax_period',pk=detail.period_id)

@require('closing.approve_close')
def adjustment(request,pk):
    p=get_object_or_404(Period,pk=pk);form=forms.AdjustmentForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        try:s.add_adjustment(user=request.user,period=p,**form.cleaned_data);messages.success(request,'Ajuste incorporado al papel de trabajo. No modifica automáticamente los asientos.');return redirect('tax_period',pk=p.pk)
        except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return page(request,'Certificado o ajuste de liquidación',mode='form',form=form,period=p,notice='No vuelva a ingresar percepciones de IVA que ya estén incluidas en la apertura de las facturas.')

@require('closing.manage_tax')
def official(request,pk):
    p=get_object_or_404(Period,pk=pk);form=forms.OfficialForm(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        data=form.cleaned_data;file=data.pop('file')
        try:imports.import_official(user=request.user,period=p,data=file.read(),filename=file.name,**data);messages.success(request,'Información importada para comparación. No se crearon facturas ni asientos.');return redirect('tax_period',pk=p.pk)
        except (ValidationError,IntegrityError,ValueError) as exc:errors(request,exc)
    return page(request,'Conciliar información de ARCA',mode='form',form=form,period=p,notice='Importe el archivo normalizado con las columnas de la plantilla. El adaptador directo para cada descarga original de ARCA requiere validación con su formato; no se adivinan columnas.',template_link=True)

@require_POST
@require('closing.manage_tax')
def status(request,pk):
    p=get_object_or_404(Period,pk=pk)
    try:s.transition(user=request.user,period=p,state=request.POST.get('state'),reason=request.POST.get('reason',''));messages.success(request,'Estado del período actualizado.')
    except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return redirect('tax_period',pk=pk)

@require('closing.manage_tax')
def bank_import(request):
    form=forms.BankImportForm(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        data=form.cleaned_data;file=data.pop('file')
        try:statement=imports.import_bank(user=request.user,data=file.read(),filename=file.name,**data);messages.success(request,'Extracto validado e importado. Tesorería no fue modificada.');return redirect('bank_statement',pk=statement.pk)
        except (ValidationError,IntegrityError,ValueError) as exc:errors(request,exc)
    return page(request,'Importar extracto bancario',mode='form',form=form,notice='Se verifican todos los saldos del extracto antes de incorporarlo. No se acepta una lectura ambigua del PDF.',bank_link=True)

@require('closing.manage_tax')
def bank_format(request):
    form=forms.FormatForm(request.POST or None)
    if request.method=='POST' and form.is_valid():form.save();messages.success(request,'Formato guardado.');return redirect('bank_import')
    return page(request,'Configurar formato bancario',mode='form',form=form,notice='Ingrese los nombres exactos de las columnas que utiliza su banco. No se requieren credenciales bancarias.')

@require('closing.read_reports')
def bank(request,pk):
    statement=get_object_or_404(Statement.objects.select_related('account'),pk=pk)
    lines=[dict(line=line,candidates=s.candidates(line) if not hasattr(line,'match') else []) for line in statement.lines.select_related('match__movement__operation','match__actor','proposal')]
    return page(request,'Conciliación · '+statement.account.name,mode='bank',statement=statement,report=s.bank_report(statement),lines=lines)

@require_POST
@require('closing.manage_tax')
def bank_action(request,pk):
    statement=get_object_or_404(Statement,pk=pk);action=request.POST.get('action')
    try:
        if action=='auto':messages.success(request,f'{s.auto_match(user=request.user,statement=statement)} coincidencias exactas conciliadas.')
        elif action=='close':s.close_bank(user=request.user,statement=statement);messages.success(request,'Conciliación cerrada sin diferencias.')
        elif action=='reopen':s.close_bank(user=request.user,statement=statement,reopen_reason=request.POST.get('reason',''));messages.success(request,'Conciliación reabierta.')
        elif action in ('match','unmatch'):
            line=get_object_or_404(BankLine,pk=request.POST.get('line'),statement=statement)
            if action=='match':s.match(user=request.user,line=line,movement=get_object_or_404(Movement,pk=request.POST.get('movement')));messages.success(request,'Movimiento conciliado.')
            else:s.unmatch(user=request.user,line=line,reason=request.POST.get('reason',''));messages.success(request,'Conciliación revertida con trazabilidad.')
        else:raise ValidationError('Acción desconocida.')
    except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return redirect('bank_statement',pk=pk)

@require('closing.approve_close')
def proposal(request,pk):
    line=get_object_or_404(BankLine,pk=pk);form=forms.ProposalForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        data=form.cleaned_data;data.pop('confirmed')
        try:
            with transaction.atomic():
                Statement.objects.select_for_update().get(pk=line.statement_id)
                if line.statement.closed_at or hasattr(line,'match') or hasattr(line,'proposal'):raise ValidationError('El cargo ya está conciliado, tiene propuesta o el extracto está cerrado.')
                p=BankProposal.objects.create(line=line,proposed_by=request.user,**data)
                s.audit(request.user,'bank_adjustment_proposed',p.pk,line=line.pk,reason=p.reason)
            messages.success(request,'Propuesta guardada. Revise el asiento antes de aprobarlo.');return redirect('proposal_review',pk=p.pk)
        except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return page(request,'Proponer ajuste de extracto',mode='form',form=form,notice=f'{line.concept} · {line.amount} {line.statement.account.currency}. La propuesta no se contabiliza hasta la aprobación explícita.')

@require('closing.approve_close')
def proposal_review(request,pk):
    p=get_object_or_404(BankProposal.objects.select_related('line__statement__account','counterpart','center'),pk=pk)
    if request.method=='POST':
        try:s.approve_bank_proposal(user=request.user,proposal=p);messages.success(request,'Ajuste aprobado, contabilizado y conciliado.');return redirect('bank_statement',pk=p.line.statement_id)
        except (ValidationError,IntegrityError) as exc:errors(request,exc)
    return page(request,'Revisar asiento de ajuste',mode='proposal',proposal=p,value=s.ledger.base(abs(p.line.amount)*p.exchange_rate))

@require('closing.read_reports')
def download(request,pk,kind):
    from .exports import export_period
    p=get_object_or_404(Period,pk=pk)
    try:return export_period(p,kind)
    except ValidationError as exc:errors(request,exc);return redirect('tax_period',pk=pk)

@require('closing.read_reports')
def bank_download(request,pk,kind):
    from .exports import export_bank
    return export_bank(get_object_or_404(Statement,pk=pk),kind)

@require('closing.manage_tax')
def official_template(request):
    response=HttpResponse('Fecha;CUIT Emisor;CUIT Receptor;Tipo;Punto de Venta;Numero;Total;Moneda\r\n',content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="plantilla_conciliacion_arca.csv"';return response
