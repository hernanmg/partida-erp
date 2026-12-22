import hashlib
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.http import HttpResponse, HttpResponseForbidden
from django.utils.cache import add_never_cache_headers
from validation_env import HOST, crypt

BANK_WRITES = {'financial_create', 'opening_create', 'settlement_create', 'transfer_create',
               'clearing_create', 'bank_import', 'bank_format', 'bank_action', 'bank_proposal',
               'proposal_review'}


class EncryptedStorage(FileSystemStorage):
    def _save(self, name, content):
        with ContentFile(crypt(content.read())) as encrypted:
            return super()._save(name, encrypted)

    def _open(self, name, mode='rb'):
        if mode != 'rb':
            raise ValueError('Solo lectura en adjuntos protegidos.')
        with super()._open(name, mode) as encrypted:
            return ContentFile(crypt(encrypted.read(), decrypt=True), name=name)


class ValidationMiddleware:
    def __init__(self, next_handler):
        self.next = next_handler

    def __call__(self, request):
        if request.META.get('REMOTE_ADDR') != HOST:
            return HttpResponseForbidden()
        try:
            length = int(request.META.get('CONTENT_LENGTH') or '0')
        except ValueError:
            return HttpResponse(status=400)
        if length > settings.FILE_UPLOAD_MAX_MEMORY_SIZE:
            return HttpResponse('La carga supera el límite de validación.', status=413)
        response = self.next(request)
        add_never_cache_headers(response)
        response['Content-Security-Policy'] = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; "
            "frame-src 'self' blob:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        match = request.resolver_match
        if match and request.user.is_authenticated and response.status_code < 400:
            action = match.url_name
            if action in ('inbox_file', 'receipt_preview_pdf') or (
                action == 'receipt_preview' and request.POST.get('receipt_action') == 'discard'
            ):
                from mobile.permissions import audit
                audit(request, 'attachment_read' if action != 'receipt_preview' else 'temporary_copy_discarded')
        return response

    def process_view(self, request, view, args, kwargs):
        name = request.resolver_match.url_name
        if not settings.VALIDATION_BANK_READY and name in BANK_WRITES and request.method != 'GET':
            from mobile.permissions import audit
            audit(request, 'bank_configuration_pending')
            return HttpResponseForbidden('La configuración de bancos y saldos iniciales requiere revisión contable.')
        if name == 'inbox_review_v1' and request.POST.get('retire_copy') == '1':
            from administration.models import InboxItem
            from mobile.permissions import audit
            item = InboxItem.objects.filter(pk=kwargs.get('inbox_id'), created_by=request.user,
                                            document__isnull=True, envelope__isnull=False).first() if request.user.is_authenticated else None
            if not item:
                audit(request, 'receipt_withdrawal_denied')
                return HttpResponseForbidden('Solo puede retirar su propia recepción pendiente.')
