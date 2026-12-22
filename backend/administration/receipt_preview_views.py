import io,time,hashlib
from pathlib import Path
from django.conf import settings
from django.db import transaction
from django.contrib import messages
from django.http import FileResponse,HttpResponseForbidden,HttpResponseBadRequest
from django.shortcuts import render,redirect
from django.urls import reverse
from django.utils import timezone
from .views import access
from . import forms,receipt_preview as preview
from .receipt_identity import report

def begin(request,form):
    upload=form.cleaned_data.get('file')
    token=preview.create(request.user,upload.read() if upload else b'',form.cleaned_data.get('qr',''),form.cleaned_data.get('pdf_password',''),upload.name if upload else '')
    return redirect('receipt_preview',token=token)

def expired(request):
    return render(request,'administration/receipt_preview_expired.html',{'title':'La prueba de lectura finalizó'},status=410)

def from_inbox(request,item):
    if item.created_by_id!=request.user.pk and not request.user.is_superuser:return HttpResponseForbidden('Solo el responsable puede retirar su copia de prueba.')
    raw=b''
    if item.file:
        with item.file.open('rb') as stream:raw=stream.read()
    token=preview.create(request.user,raw,item.qr,filename=item.file.name if item.file else '',metadata=item.suggestions if item.suggestions.get('reader_version')==2 else None)
    if request.POST.get('retire_copy')=='1':
        from .models import InboxItem
        with transaction.atomic():
            locked=InboxItem.objects.select_for_update().get(pk=item.pk)
            if locked.document_id:
                preview.discard(token);return HttpResponseBadRequest('El comprobante ya fue contabilizado; su respaldo no se retira.')
            if locked.file:
                path=Path(locked.file.path).resolve()
                if not path.is_relative_to(Path(settings.MEDIA_ROOT).resolve()) or hashlib.sha256(path.read_bytes()).digest()!=hashlib.sha256(raw).digest():
                    preview.discard(token);return HttpResponseBadRequest('El archivo cambió durante la lectura. No se retiró ninguna copia.')
                try:path.unlink()
                except OSError:
                    preview.discard(token);return HttpResponseBadRequest('El PDF está abierto en otra ventana. Cerrá esa vista y reintentá retirar la copia.')
            old_id=locked.pk;locked.delete()
        preview.moved.set(str(old_id),dict(token=token,user_id=request.user.pk),timeout=preview.TTL)
    return redirect('receipt_preview',token=token)

@access
def result(request,token):
    item=preview.get(token,request.user)
    if not item:return expired(request)
    identity_form=None
    if request.method=='POST':
        action=request.POST.get('receipt_action')
        if action=='discard':
            preview.discard(token);messages.success(request,'Prueba descartada. Se eliminaron el archivo temporal y sus datos de lectura.');return redirect('inbox_create')
        if action=='reread':
            form=forms.PDFPasswordForm(request.POST)
            if form.is_valid():preview.reread(token,item,form.cleaned_data['pdf_password'])
            else:messages.error(request,'La contraseña no puede superar 256 caracteres.')
            return redirect('receipt_preview',token=token)
        if action=='choose_source':
            form=forms.ReceiptSourceForm(request.POST)
            if not item['metadata'].get('conflicts'):return HttpResponseBadRequest('No hay diferencias entre fuentes para resolver.')
            if form.is_valid():
                choice=dict(source=form.cleaned_data['receipt_source'],reason=form.cleaned_data['receipt_reason'],by=request.user.pk,at=timezone.now().isoformat())
                preview.choose(token,item,choice)
            else:messages.error(request,'Elegí una fuente y explicá el motivo de la revisión.')
            return redirect('receipt_preview',token=token)
        if action=='identity':
            identity_form=forms.ReceiptIdentityForm(request.POST)
            if identity_form.is_valid():
                item['company_id']=getattr(identity_form.cleaned_data['company'],'pk',None);item['supplier_id']=getattr(identity_form.cleaned_data['supplier'],'pk',None)
                preview.update(token,item)
        else:return HttpResponseBadRequest('Esta prueba solo permite verificar lectura. No admite aprobación ni contabilización.')
    from organization.models import Company
    from suppliers.models import Supplier
    company=Company.objects.filter(pk=item.get('company_id'),active=True).first() if item.get('company_id') else None
    supplier=Supplier.objects.filter(pk=item.get('supplier_id'),active=True).first() if item.get('supplier_id') else None
    identity=report(item['metadata'],company,supplier)
    if identity_form is None:identity_form=forms.ReceiptIdentityForm(initial={'company':identity['company'],'supplier':identity['supplier']})
    response=render(request,'administration/receipt_preview.html',dict(title='Verificar lectura · sin contabilizar',receipt_review=item['metadata'],identity=identity,identity_form=identity_form,
        source_url=reverse('receipt_preview_pdf',kwargs={'token':token}) if item['file'] else None,minutes=max(1,int((item['expires']-time.time()+59)//60))))
    response['Cache-Control']='no-store';return response

@access
def source(request,token):
    item=preview.get(token,request.user)
    if not item or not item['file']:return expired(request)
    response=FileResponse(io.BytesIO(item['file']),content_type='application/pdf')
    response['Content-Disposition']='inline; filename="lectura-temporal.pdf"';response['Cache-Control']='no-store';response['X-Content-Type-Options']='nosniff'
    return response
