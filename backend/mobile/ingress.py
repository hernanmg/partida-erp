from pathlib import Path
import hashlib,uuid,threading,time
from datetime import timedelta
from django.db import transaction,connection
from django.core.files.base import ContentFile
from django.conf import settings
from django.utils import timezone
from django.core.exceptions import ValidationError
from administration.models import InboxItem
from administration.receipt_preview import analyze_bytes
from administration.receipt_identity import demo_receiver_mismatch
from .models import ReceiptEnvelope,SecurityEvent
from .forms import file_type

def ingest(user,*,data=b'',qr='',filename='',origin='desktop',request_key=None,password=''):
    if not user.has_perm('mobile.receive_receipt'):raise PermissionError('No tenés permiso para recibir comprobantes.')
    if len(data)>10*1024*1024:raise ValidationError('El archivo supera 10 MB.')
    mime,ext=file_type(data[:48]) if data else ('text/plain','.txt')
    key=request_key or uuid.uuid4();digest=hashlib.sha256(data+qr.encode()).hexdigest()
    existing=ReceiptEnvelope.objects.filter(request_key=key).first()
    if existing:
        if existing.uploaded_by_id!=user.pk or existing.sha256!=digest:raise ValidationError('La referencia de recepción ya se utilizó con otro archivo.')
        return existing,False
    metadata=analyze_bytes(data,qr,password)
    path=None
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:cursor.execute('SELECT pg_advisory_xact_lock(%s)',[int.from_bytes(key.bytes[:8],byteorder='big',signed=True)])
            existing=ReceiptEnvelope.objects.filter(request_key=key).first()
            if existing:
                if existing.uploaded_by_id!=user.pk or existing.sha256!=digest:raise ValidationError('Referencia de recepción incompatible.')
                return existing,False
            item=InboxItem(created_by=user,qr=qr,suggestions=metadata)
            counts=metadata.get('counts',{});item.warnings=f"{counts.get('found',0)} encontrados · {counts.get('inferred',0)} inferidos · {counts.get('pending',0)} pendientes."
            if data:item.file.save(uuid.uuid4().hex+ext,ContentFile(data),save=False);path=Path(item.file.path)
            item.save()
            expires=timezone.now()+timedelta(minutes=15) if demo_receiver_mismatch(metadata) else None
            receipt=ReceiptEnvelope.objects.create(inbox=item,request_key=key,origin=origin,uploaded_by=user,sha256=digest,content_type=mime,original_name=Path(filename).name[:160],expires_at=expires,
                processing_state='error' if metadata.get('status') not in ('ok','password_required') else 'review')
            SecurityEvent.objects.create(actor=user,receipt=receipt,action='receipt_received',detail=origin)
            return receipt,True
    except Exception:
        if path and path.exists() and path.resolve().is_relative_to(Path(settings.MEDIA_ROOT).resolve()):path.unlink()
        raise

def expire_receipts():
    for receipt in ReceiptEnvelope.objects.filter(expires_at__lte=timezone.now(),inbox__document__isnull=True).exclude(processing_state='expired').select_related('inbox'):
        with transaction.atomic():
            current=ReceiptEnvelope.objects.select_for_update().select_related('inbox').get(pk=receipt.pk)
            if current.inbox.document_id or current.processing_state=='expired':continue
            item=current.inbox
            if item.file:
                path=Path(item.file.path).resolve()
                if not path.is_relative_to(Path(settings.MEDIA_ROOT).resolve()):continue
                try:path.unlink(missing_ok=True)
                except OSError:continue
            item.file='';item.qr='';item.suggestions={};item.warnings='La copia temporal de prueba se eliminó. El original no se modificó.'
            item.save(update_fields=['file','qr','suggestions','warnings'])
            current.processing_state='expired';current.original_name='';current.save(update_fields=['processing_state','original_name'])
            SecurityEvent.objects.create(receipt=current,action='demo_copy_expired')

def start_retention():
    def run():
        from django.db import close_old_connections
        while True:
            try:expire_receipts()
            except Exception as exc:
                from administration.receipt_runtime import logger
                logger.warning('Demo retention unavailable exception=%s',type(exc).__name__)
            finally:close_old_connections()
            time.sleep(30)
    threading.Thread(target=run,name='receipt-retention',daemon=True).start()
