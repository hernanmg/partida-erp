import json,uuid,hashlib
from django.shortcuts import render,redirect,get_object_or_404
from django.http import FileResponse,HttpResponseForbidden,HttpResponseBadRequest,JsonResponse
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError,PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models,transaction
from administration import views as original,forms
from administration.models import InboxItem
from administration.inbox import analyze
from administration.receipt_identity import report as identity_report, demo_receiver_mismatch
from .models import ReceiptEnvelope,SecurityEvent
from .permissions import require,audit
from .forms import ReceiptUploadForm
from .ingress import ingest,expire_receipts

def sync_demo_retention(envelope,item):
    if not envelope:return
    from django.conf import settings
    from django.utils import timezone
    from datetime import timedelta
    if getattr(settings,'ERP_SYNTHETIC_DEMO',False) and not item.document_id and demo_receiver_mismatch(item.suggestions) and not envelope.expires_at:
        envelope.expires_at=timezone.now()+timedelta(minutes=15);envelope.save(update_fields=['expires_at'])

@login_required
def home(request):
    if request.user.has_perm('closing.read_reports'):return redirect('accountant')
    if request.user.has_perm('mobile.view_management'):return redirect('dashboard_v1')
    if request.user.has_perm('mobile.view_receiptenvelope'):return redirect('inbox_list_v1')
    return redirect('profile_v13')

@login_required
def profile(request):return render(request,'mobile/profile.html',{'title':'Mi acceso a IA ERP'})

@require('mobile.view_receiptenvelope','mobile.receive_receipt')
def inbox(request):
    expire_receipts()
    items=InboxItem.objects.select_related('created_by','document','envelope').order_by('-id')
    if not request.user.has_perm('mobile.view_all_receipts'):items=items.filter(created_by=request.user)
    selected=request.GET.get('state','')
    if selected=='review':items=items.filter(document__isnull=True).exclude(envelope__processing_state='expired')
    elif selected=='posted':items=items.filter(document__isnull=False)
    rows=[]
    for item in items:
        envelope=getattr(item,'envelope',None)
        rows.append({'item':item,'envelope':envelope,'state':'Borrador' if item.draft and not item.document_id and not (envelope and envelope.expires_at) else envelope.state_label if envelope else 'Contabilizado' if item.document_id else 'Pendiente de revisión'})
    return render(request,'mobile/inbox.html',{'title':'Bandeja de comprobantes','rows':rows,'pending_count':items.filter(document__isnull=True).exclude(envelope__processing_state='expired').count()})

@require('mobile.receive_receipt')
def receive(request):
    files=request.FILES.copy()
    data=request.POST.copy() if request.method=='POST' else None
    if 'camera_file' in files:
        if 'file' in files:return HttpResponseBadRequest('Elegí una sola factura por recepción.')
        files['file']=files['camera_file'];data['origin']='camera'
    form=ReceiptUploadForm(data,files or None)
    if request.method=='POST' and form.is_valid():
        upload=form.cleaned_data.get('file')
        try:
            receipt,created=ingest(request.user,data=upload.read() if upload else b'',qr=form.cleaned_data['qr'],filename=upload.name if upload else '',origin=form.cleaned_data['origin'],request_key=form.cleaned_data['receipt_key'],password=form.cleaned_data['pdf_password'])
            messages.success(request,'Comprobante recibido en la bandeja. La aprobación contable sigue pendiente.' if created else 'El comprobante ya había sido recibido; no se duplicó.')
            return redirect('inbox_review_v1',inbox_id=receipt.inbox_id)
        except ValidationError as exc:form.add_error(None,exc)
    return render(request,'mobile/receive.html',{'title':'Recibir factura','form':form})

@require('mobile.receive_receipt')
def legacy_receive(request):
    # Compatibility with the existing read-only laboratory and regression suite.
    if request.user.has_perm('administration.add_document'):return original.inbox_create(request)
    if request.method=='POST':
        form=forms.UploadForm(request.POST,request.FILES or None)
        if form.is_valid():
            from administration.receipt_preview_views import begin
            return begin(request,form)
    else:form=forms.UploadForm()
    return render(request,'administration/inbox_upload_v2.html',{'title':'Verificar lectura de comprobante','form':form,'receipt_mode':'verify'})

def permitted_item(request,pk):
    item=get_object_or_404(InboxItem.objects.select_related('envelope','document','created_by'),pk=pk)
    if item.created_by_id!=request.user.pk and not request.user.has_perm('mobile.view_all_receipts'):
        audit(request,'receipt_access_denied');raise PermissionDenied('Solo podés consultar los comprobantes autorizados a tu perfil.')
    return item

@require('mobile.view_receiptenvelope','mobile.receive_receipt','mobile.review_receipt')
def review(request,inbox_id):
    expire_receipts()
    if not InboxItem.objects.filter(pk=inbox_id).exists():
        from administration.receipt_preview import moved
        link=moved.get(str(inbox_id))
        if link and link['user_id']==request.user.pk:return redirect('receipt_preview',token=link['token'])
    item=permitted_item(request,inbox_id);envelope=getattr(item,'envelope',None)
    if envelope and envelope.processing_state=='expired':return render(request,'mobile/expired.html',{'title':'Prueba de lectura finalizada'},status=410)
    action=request.POST.get('receipt_action','')
    if action=='verify_only' and envelope:
        if item.document_id or not (request.user.has_perm('mobile.review_receipt') or request.user.has_perm('mobile.receive_receipt') and item.created_by_id==request.user.pk):
            audit(request,'receipt_withdrawal_denied',envelope);return HttpResponseForbidden('Tu perfil no puede retirar esta recepción.')
        from administration import receipt_preview
        raw=item.file.read() if item.file else b''
        if item.file:item.file.close()
        token=receipt_preview.create(request.user,raw,item.qr,filename=envelope.original_name,metadata=item.suggestions)
        if request.POST.get('retire_copy')=='1' and not item.document_id:
            from django.utils import timezone
            envelope.expires_at=timezone.now();envelope.save(update_fields=['expires_at']);audit(request,'receipt_withdrawn',envelope);expire_receipts()
        return redirect('receipt_preview',token=token)
    if request.user.has_perm('mobile.approve_receipt') and request.user.has_perm('administration.add_document'):
        if request.method=='POST' and action not in ('reread','choose_source','verify_only') and envelope and envelope.expires_at:
            audit(request,'demo_identity_post_denied',envelope);return HttpResponseForbidden('Los CUIT originales no corresponden a la demostración. Esta recepción solo permite verificar la lectura; no puede contabilizarse.')
        already_posted=bool(item.document_id)
        response=original.document_create(request,inbox_id=inbox_id)
        if not InboxItem.objects.filter(pk=inbox_id).exists():return response
        item.refresh_from_db()
        sync_demo_retention(envelope,item)
        if request.method=='POST' and item.document_id and not already_posted and envelope:audit(request,'receipt_posted',envelope,'Confirmado por el motor contable del servidor')
        return response
    form=None
    if request.user.has_perm('mobile.review_receipt') and not item.document_id and not (envelope and envelope.expires_at):
        from administration.receipt_workflow import ReceiptForm, initial_values, save_draft, check_revision
        initial = initial_values(item, {'flow': 'purchase'})
        form = ReceiptForm(request.POST if request.method == 'POST' and action == 'save_proposal' else None,
                           initial=initial)
        form.fields['reviewed'].required = False
        if request.method=='POST':
            if action=='save_proposal':
                try:
                    with transaction.atomic():
                        locked = InboxItem.objects.select_for_update().get(pk=inbox_id)
                        if locked.document_id:
                            return HttpResponseForbidden('El comprobante ya fue contabilizado.')
                        check_revision(locked, request.POST)
                        save_draft(locked, request.user, form, action='proposal')
                        audit(request,'proposal_updated',envelope)
                    messages.success(request,'Propuesta guardada. No se contabilizó el comprobante.')
                    return redirect('inbox_review_v1',inbox_id=item.pk)
                except ValidationError as exc:
                    form.add_error(None, exc)
            if action=='reread':
                pwd=forms.PDFPasswordForm(request.POST)
                if pwd.is_valid():analyze(item,password=pwd.cleaned_data['pdf_password']);sync_demo_retention(envelope,item);audit(request,'receipt_reread',envelope);return redirect('inbox_review_v1',inbox_id=item.pk)
            if action=='choose_source':
                choice=forms.ReceiptSourceForm(request.POST)
                if choice.is_valid() and item.suggestions.get('conflicts'):
                    from django.utils import timezone
                    analyze(item,source_choice={'source':choice.cleaned_data['receipt_source'],'reason':choice.cleaned_data['receipt_reason'],'by':request.user.pk,'at':timezone.now().isoformat()});audit(request,'source_chosen',envelope);return redirect('inbox_review_v1',inbox_id=item.pk)
            if action not in ('save_proposal','reread','choose_source'):audit(request,'approval_denied',envelope);return HttpResponseForbidden('Tu perfil puede revisar, pero no aprobar ni contabilizar.')
    elif request.method=='POST':audit(request,'approval_denied',envelope);return HttpResponseForbidden('Tu perfil no permite modificar ni contabilizar esta recepción.')
    return render(request,'mobile/review.html',{'title':'Revisar recepción','item':item,'receipt_review':item.suggestions,'receipt_read_only':not request.user.has_perm('mobile.review_receipt') or bool(item.document_id),'identity':identity_report(item.suggestions),'source_url':request.build_absolute_uri('/revision/pdf/'+str(item.pk)+'/') if item.file else None,'form':form,'envelope':envelope})

@require('mobile.view_receiptenvelope','mobile.receive_receipt','mobile.review_receipt')
def source(request,pk):
    item=permitted_item(request,pk)
    if not item.file:return HttpResponseBadRequest('El archivo ya no está disponible.')
    envelope = getattr(item, 'envelope', None)
    stream = item.file.open('rb')
    if envelope:
        mime = envelope.content_type
    else:
        from .forms import file_type
        try:
            mime, _ = file_type(stream.read(48))
        except ValidationError:
            mime = 'application/octet-stream'
        stream.seek(0)
    response = FileResponse(stream, content_type=mime)
    ext={'application/pdf':'.pdf','image/jpeg':'.jpg','image/png':'.png','image/webp':'.webp','image/heic':'.heic'}.get(mime,'.bin')
    response['Content-Disposition']='inline; filename="comprobante'+ext+'"';response['Content-Security-Policy']="sandbox; default-src 'none'";response['Cache-Control']='no-store'
    return response

def online(request):
    response=JsonResponse({'online':True,'authenticated':request.user.is_authenticated,'user_id':request.user.pk if request.user.is_authenticated else None,'version':'1.3'});response['Cache-Control']='no-store';return response
