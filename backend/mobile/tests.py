import json,uuid,tempfile,hashlib,sys,io
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase,Client,override_settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from administration.tests import Factory
from administration.models import Document,Operation,InboxItem,Movement,Settlement
from administration.receipt_runtime import pdf
from .roles import configure_roles
from .models import ReceiptEnvelope,SecurityEvent
from .ingress import ingest,expire_receipts
from . import share

ROOT=Path(__file__).resolve().parents[2];FIX=ROOT/'qa_recepcion_integral/fixtures'
class MobileWorkflow(Factory,TestCase):
    def setUp(self):
        self.prepare();configure_roles()
        self.admin=get_user_model().objects.get(username='administracion_demo');self.receiver=get_user_model().objects.get(username='recepcion_demo');self.reviewer=get_user_model().objects.get(username='revision_demo');self.viewer=get_user_model().objects.get(username='consulta_demo');self.treasurer=get_user_model().objects.get(username='tesoreria_demo')
        self.client.force_login(self.receiver)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);override=override_settings(MEDIA_ROOT=temp.name);override.enable();self.addCleanup(override.disable)
        self.addCleanup(lambda:[share.discard(token) for token in list(share.timers)])
    def qr(self,number=77,receiver=None):return json.dumps(dict(ver=1,fecha=str(self.today),cuit=self.supplier.cuit,tipoCmp=1,ptoVta=3,nroCmp=number,importe=1122.75,moneda='PES',ctz=1,tipoDocRec=80,nroDocRec=receiver or self.company.cuit))
    def received(self,data=None,number=77):
        response=self.client.post(reverse('receive_v13'),{'receipt_key':str(uuid.uuid4()),'origin':'mobile','qr':self.qr(number),**(data or {})})
        self.assertEqual(response.status_code,302);return ReceiptEnvelope.objects.latest('pk'),response.url
    def document_data(self,number=77):return dict(key=str(uuid.uuid4()),date=str(self.today),unit=self.unit.pk,center=self.center.pk,flow='purchase',document_type='invoice',letter='A',supplier=self.supplier.pk,point_of_sale=3,number=number,due_date=str(self.today),currency='ARS',exchange_rate='1',net='1000',discount='50',vat='162.75',taxes='10',total='1122.75',issuer_cuit=self.supplier.cuit,receiver_cuit=self.company.cuit,reviewed='on')
    def counts(self):return [model.objects.count() for model in (Document,Operation,Movement,Settlement)]
    def test_receipt_is_central_with_actor_origin_date_and_no_accounting(self):
        before=self.counts();receipt,url=self.received()
        self.assertEqual(receipt.uploaded_by,self.receiver);self.assertEqual(receipt.origin,'mobile');self.assertTrue(receipt.received_at);self.assertEqual(self.counts(),before)
        self.assertContains(self.client.get(reverse('inbox_list_v1')),self.receiver.username)
        self.client.force_login(self.reviewer);self.assertContains(self.client.get(reverse('inbox_list_v1')),self.receiver.username)
        self.assertContains(self.client.get(url),'Guardar propuesta');self.assertFalse(Document.objects.exists())
    def test_receiver_cannot_approve_even_with_forged_form(self):
        receipt,url=self.received();before=self.counts()
        self.assertEqual(self.client.post(url,self.document_data()).status_code,403);self.assertEqual(self.client.post(reverse('document_create'),self.document_data()).status_code,403)
        self.assertEqual(self.counts(),before);self.assertTrue(SecurityEvent.objects.filter(actor=self.receiver,action__in=['approval_denied','permission_denied']).exists())
    def test_own_receipts_scope_and_file_authorization_are_server_enforced(self):
        receipt,url=self.received({'file':SimpleUploadedFile('ficticia.pdf',(FIX/'digital_a_multialicuota.pdf').read_bytes())})
        other=get_user_model().objects.create_user('other-receiver');other.groups.add(Group.objects.get(name='IA ERP 1.3 · Recepción'));self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code,403);self.assertEqual(self.client.get(reverse('inbox_file',args=[receipt.inbox_id])).status_code,403)
        self.assertNotContains(self.client.get(reverse('inbox_list_v1')),self.receiver.username)
    def test_reviewer_saves_proposal_preserving_original_and_cannot_post(self):
        receipt,url=self.received();original=receipt.inbox.suggestions['qr_raw'];self.client.force_login(self.reviewer);before=self.counts()
        response=self.client.post(url,{**self.document_data(),'receipt_action':'save_proposal','reviewed':''})
        self.assertEqual(response.status_code,302);receipt.inbox.refresh_from_db();self.assertEqual(receipt.inbox.suggestions['qr_raw'],original);self.assertEqual(self.counts(),before)
        self.assertEqual(self.client.post(url,self.document_data()).status_code,403)
        self.assertTrue(SecurityEvent.objects.filter(actor=self.reviewer,action='proposal_updated').exists())
    def test_approver_can_post_from_same_receipt_once_and_accounting_balances(self):
        receipt,url=self.received();self.client.force_login(self.admin)
        response=self.client.post(url,self.document_data());self.assertEqual(response.status_code,302)
        receipt.inbox.refresh_from_db();self.assertIsNotNone(receipt.inbox.document_id);self.assertEqual(Document.objects.count(),1);self.consistent()
        self.assertEqual(self.client.post(url,self.document_data()).status_code,302);self.assertEqual(Document.objects.count(),1)
        self.assertEqual(SecurityEvent.objects.filter(receipt=receipt,action='receipt_posted').count(),1)
    def test_receipt_upload_is_idempotent_and_key_cannot_be_rebound(self):
        key=str(uuid.uuid4());data={'receipt_key':key,'origin':'mobile','qr':self.qr()}
        self.assertEqual(self.client.post(reverse('receive_v13'),data).status_code,302);self.assertEqual(self.client.post(reverse('receive_v13'),data).status_code,302);self.assertEqual(ReceiptEnvelope.objects.count(),1)
        self.assertEqual(self.client.post(reverse('receive_v13'),{**data,'qr':self.qr(78)}).status_code,200);self.assertEqual(ReceiptEnvelope.objects.count(),1)
    def test_read_only_role_cannot_withdraw_or_modify_receipts(self):
        receipt,url=self.received();self.client.force_login(self.viewer);before=self.counts()
        self.assertEqual(self.client.post(url,{'receipt_action':'verify_only','retire_copy':'1'}).status_code,403)
        self.assertEqual(self.client.post(url,self.document_data()).status_code,403);self.assertEqual(self.counts(),before)
    def test_permission_matrix_for_all_major_modules(self):
        paths=[('dashboard_v1',200),('documents',200),('treasury_v1',200),('journal_v1',200),('ledger',200),('accounts_v1',200),('operations',200),('suppliers_v1',200),('customers_v1',200)]
        self.client.force_login(self.viewer)
        for name,status in paths:self.assertEqual(self.client.get(reverse(name)).status_code,status,name)
        for name in ('document_create','settlement_create','supplier_create_v1','manual_create','financial_create'):self.assertEqual(self.client.get(reverse(name)).status_code,403,name)
        self.client.force_login(self.receiver)
        for name in ('dashboard_v1','documents','treasury_v1','journal_v1','ledger','accounts_v1','operations'):self.assertEqual(self.client.get(reverse(name)).status_code,403,name)
    def test_treasury_role_can_register_payment_without_invoice_approval(self):
        doc=self.document();self.client.force_login(self.treasurer)
        data=dict(key=str(uuid.uuid4()),date=str(self.today),document=doc.pk,account=self.bank.pk,amount='10',fees='0',interest='0',exchange_rate='1',method='transfer',reference='MOBILE-FICTITIOUS-ONLY')
        self.assertEqual(self.client.post(reverse('settlement_create'),data).status_code,302);self.assertEqual(doc.paid,10);self.consistent()
        self.assertEqual(self.client.post(reverse('document_create'),self.document_data()).status_code,403)
    def test_contact_edit_permissions_and_other_server_guards(self):
        self.client.force_login(self.viewer);before=self.supplier.business_name
        self.assertEqual(self.client.post(reverse('supplier_edit_v1',args=[self.supplier.pk]),{'business_name':'forged','cuit':self.supplier.cuit,'active':'on'}).status_code,403)
        self.supplier.refresh_from_db();self.assertEqual(self.supplier.business_name,before)
        self.client.force_login(self.admin);self.assertEqual(self.client.get(reverse('supplier_edit_v1',args=[self.supplier.pk])).status_code,200)
    def test_demo_wrong_identity_cannot_be_posted_even_after_form_tampering(self):
        receipt,url=self.received({'qr':self.qr(receiver='30718772563')});self.assertIsNotNone(receipt.expires_at);self.client.force_login(self.admin);before=self.counts()
        self.assertEqual(self.client.post(url,self.document_data()).status_code,403);self.assertEqual(self.counts(),before)
    def test_expiration_clears_only_unposted_demo_copy(self):
        receipt,url=self.received({'qr':self.qr(receiver='30718772563')});receipt.expires_at=timezone.now()-timedelta(seconds=1);receipt.save(update_fields=['expires_at']);before=self.counts()
        expire_receipts();receipt.refresh_from_db();receipt.inbox.refresh_from_db();self.assertEqual(receipt.processing_state,'expired');self.assertEqual(receipt.inbox.qr,'');self.assertEqual(receipt.inbox.suggestions,{});self.assertEqual(self.counts(),before)
        self.assertEqual(self.client.get(url).status_code,410)
    def test_photo_jpeg_and_heic_use_existing_ocr_and_keep_original_bytes(self):
        photo=(FIX/'foto_factura.jpg').read_bytes();receipt,url=self.received({'qr':'','file':SimpleUploadedFile('foto.jpg',photo,content_type='image/jpeg')})
        self.assertEqual(receipt.content_type,'image/jpeg');self.assertEqual(Path(receipt.inbox.file.path).read_bytes(),photo);self.assertEqual(str(receipt.inbox.suggestions['initial']['number']),'77')
        self.assertTrue(any('OCR' in page['method'] for page in receipt.inbox.suggestions['pages']))
        sys.path.insert(0,str(ROOT/'receipt_runtime/python'))
        from PIL import Image
        from pillow_heif import register_heif_opener
        register_heif_opener();image=Image.open(io.BytesIO(photo));buffer=io.BytesIO();image.save(buffer,format='HEIF',quality=80)
        receipt2,_=self.received({'qr':'','file':SimpleUploadedFile('foto.heic',buffer.getvalue(),content_type='image/heic')},number=78)
        self.assertEqual(receipt2.content_type,'image/heic');self.assertEqual(str(receipt2.inbox.suggestions['initial']['number']),'77');self.assertFalse(Document.objects.exists())
    def test_camera_file_channel_and_csrf_are_checked(self):
        response=self.client.post(reverse('receive_v13'),{'receipt_key':str(uuid.uuid4()),'origin':'desktop','camera_file':SimpleUploadedFile('camera.jpg',(FIX/'foto_factura.jpg').read_bytes())})
        self.assertEqual(response.status_code,302);self.assertEqual(ReceiptEnvelope.objects.get().origin,'camera')
        client=Client(enforce_csrf_checks=True);client.force_login(self.receiver);self.assertEqual(client.post(reverse('receive_v13'),{'receipt_key':str(uuid.uuid4()),'origin':'mobile','qr':self.qr()}).status_code,403)
    def test_share_target_stages_then_requires_csrf_confirmation_and_role(self):
        client=Client(enforce_csrf_checks=True);client.force_login(self.receiver);before=self.counts()
        response=client.post(reverse('share_target'),{'files':SimpleUploadedFile('compartida.pdf',(FIX/'digital_a_multialicuota.pdf').read_bytes())},HTTP_ORIGIN='http://testserver',HTTP_SEC_FETCH_SITE='same-origin')
        self.assertEqual(response.status_code,302);self.assertEqual(ReceiptEnvelope.objects.count(),0);self.assertEqual(self.counts(),before)
        url=response.url;self.assertEqual(client.get(url).status_code,200);self.assertEqual(client.post(url,{'confirm':'yes'}).status_code,403)
        page=client.get(url);token=page.cookies.get('iaerp_v13_csrf') or client.cookies.get('iaerp_v13_csrf')
        self.assertIsNotNone(token);response=client.post(url,{'confirm':'yes','csrfmiddlewaretoken':token.value})
        self.assertEqual(response.status_code,302);self.assertEqual(ReceiptEnvelope.objects.get().origin,'share');self.assertEqual(self.counts(),before)
        self.assertEqual(client.get(url).status_code,410)
    def test_cross_site_share_and_another_session_are_rejected(self):
        response=self.client.post(reverse('share_target'),{'files':SimpleUploadedFile('invoice.pdf',(FIX/'digital_a_multialicuota.pdf').read_bytes())},HTTP_ORIGIN='https://other.example',HTTP_SEC_FETCH_SITE='cross-site');self.assertEqual(response.status_code,403)
        response=self.client.post(reverse('share_target'),{'files':SimpleUploadedFile('invoice.pdf',(FIX/'digital_a_multialicuota.pdf').read_bytes())});self.assertEqual(response.status_code,302)
        other=Client();other.force_login(self.receiver);self.assertEqual(other.get(response.url).status_code,410)
    def test_manifest_worker_and_no_private_cache_headers(self):
        self.client.force_login(self.admin)
        response=self.client.get(reverse('pwa_manifest'));manifest=response.json();self.assertEqual(manifest['display'],'standalone');self.assertEqual(manifest['share_target']['enctype'],'multipart/form-data')
        response=self.client.get(reverse('pwa_worker'));self.assertEqual(response.status_code,200);self.assertEqual(response['Service-Worker-Allowed'],'/')
        for name in ('dashboard_v1','inbox_list_v1','treasury_v1','journal_v1'):self.assertIn('no-store',self.client.get(reverse(name))['Cache-Control'])
        self.assertNotContains(self.client.get(reverse('pwa_offline')),self.company.cuit)
