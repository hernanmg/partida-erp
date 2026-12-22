from pathlib import Path
import json,tempfile,time,uuid,hashlib
from unittest.mock import patch
from django.test import TestCase,Client,override_settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from accounting.models import JournalEntry,JournalLine
from organization.models import Company
from suppliers.models import Supplier
from .models import InboxItem,Document,Operation,Movement,Settlement,AuditEvent
from .tests import Factory
from .tests_receipts import payload
from . import receipt_preview as preview

ROOT=Path(__file__).resolve().parents[2]

class SafeReadingPreview(Factory,TestCase):
    def setUp(self):
        self.prepare();self.client.force_login(self.user)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        override=override_settings(MEDIA_ROOT=temp.name);override.enable();self.addCleanup(override.disable)
        self.addCleanup(self.clear_previews)

    def clear_previews(self):
        for token in list(preview.timers):preview.discard(token)

    def snapshot(self):
        models=(InboxItem,Document,Operation,Movement,Settlement,AuditEvent,JournalEntry,JournalLine,Company,Supplier)
        return ([model.objects.count() for model in models],list(Document.objects.values_list('pk','total')),[(d.pk,d.balance) for d in Document.objects.all()],list(Company.objects.values_list('pk','cuit')),list(Supplier.objects.values_list('pk','cuit')))

    def begin(self,**changes):
        data={'receipt_mode':'verify','qr':payload(nroDocRec='30718772563')};data.update(changes)
        response=self.client.post(reverse('inbox_create'),data);self.assertEqual(response.status_code,302)
        token=response.url.rstrip('/').split('/')[-1];self.assertIsNotNone(preview.get(token,self.user))
        return token,response.url

    def data(self,**changes):
        result=dict(key=str(uuid.uuid4()),date=str(self.today),unit=self.unit.pk,center=self.center.pk,flow='purchase',document_type='invoice',letter='A',supplier=self.supplier.pk,point_of_sale=1,number=77,due_date=str(self.today),currency='ARS',exchange_rate='1',net='100',discount='0',vat='21',taxes='0',total='121',issuer_cuit=self.supplier.cuit,receiver_cuit=self.company.cuit,reviewed='on')
        result.update(changes);return result

    def test_default_ui_separates_reading_from_accounting(self):
        response=self.client.get(reverse('inbox_create'))
        self.assertContains(response,'name="receipt_mode" value="verify"');self.assertContains(response,'Verificar lectura');self.assertContains(response,'Recepción contable');self.assertContains(response,'15 minutos')
        response=self.client.get(reverse('inbox_create')+'?mode=accounting');self.assertContains(response,'name="receipt_mode" value="accounting"')

    def test_real_receiver_can_be_verified_without_any_business_writes(self):
        self.document();before=self.snapshot()
        with patch('administration.services.record_document') as posting:
            token,url=self.begin();response=self.client.get(url)
            self.assertContains(response,'30-71877256-3');self.assertContains(response,'sin contabilizar');self.assertNotContains(response,'Aprobar y contabilizar');posting.assert_not_called()
        self.assertEqual(self.snapshot(),before)
        value=preview.get(token,self.user);self.assertEqual(value['metadata']['initial']['receiver_cuit'],'30718772563')

    def test_identity_selection_names_both_cuits_and_does_not_modify_records(self):
        token,url=self.begin();before=self.snapshot()
        response=self.client.post(url,{'receipt_action':'identity','company':self.company.pk,'supplier':self.supplier.pk})
        self.assertContains(response,'30-71877256-3');self.assertContains(response,self.company.legal_name);self.assertContains(response,'Empresa / Unidad de negocio')
        self.assertContains(response,self.company.cuit[:2]+'-'+self.company.cuit[2:10]+'-'+self.company.cuit[-1]);self.assertEqual(self.snapshot(),before)

    def test_pdf_bytes_and_proposals_preserved_but_not_saved_in_inbox(self):
        path=ROOT/'qa_recepcion_integral/fixtures/digital_a_multialicuota.pdf';original=path.read_bytes()
        temp_root=ROOT/'receipt_runtime/tmp';before_temp=set(temp_root.glob('lectura_*')) if temp_root.exists() else set();before=self.snapshot()
        token,url=self.begin(qr='',file=SimpleUploadedFile('ficticia.pdf',original,content_type='application/pdf'))
        value=preview.get(token,self.user);self.assertEqual(value['sha256'],hashlib.sha256(original).hexdigest());self.assertEqual(value['file'],original)
        response=self.client.get(reverse('receipt_preview_pdf',kwargs={'token':token}));self.assertEqual(b''.join(response.streaming_content),original)
        self.assertEqual(response['Cache-Control'],'no-store');self.assertEqual(self.snapshot(),before);self.assertEqual(set(temp_root.glob('lectura_*')),before_temp)

    def test_forged_approval_on_preview_is_rejected_without_accounting(self):
        token,url=self.begin();before=self.snapshot()
        with patch('administration.services.record_document') as posting:
            response=self.client.post(url,{**self.data(),'receipt_action':'approve'})
            self.assertEqual(response.status_code,400);posting.assert_not_called()
        self.assertEqual(self.snapshot(),before)

    def test_other_users_and_missing_csrf_cannot_access_or_change_preview(self):
        token,url=self.begin();other=get_user_model().objects.create_superuser('other-preview','other@example.test','fictitious-only')
        client=Client();client.force_login(other);self.assertEqual(client.get(url).status_code,410)
        self.assertIsNone(preview.get(token,other))
        protected=Client(enforce_csrf_checks=True);protected.force_login(self.user)
        self.assertEqual(protected.post(url,{'receipt_action':'discard'}).status_code,403);self.assertIsNotNone(preview.get(token,self.user))

    def test_discard_removes_report_and_file_from_memory(self):
        token,url=self.begin();before=self.snapshot()
        self.assertEqual(self.client.post(url,{'receipt_action':'discard'}).status_code,302)
        self.assertIsNone(preview.get(token,self.user));self.assertEqual(self.client.get(url).status_code,410);self.assertEqual(self.snapshot(),before)

    def test_expiry_actively_removes_private_data(self):
        with patch.object(preview,'TTL',.05):token=preview.create(self.user,qr=payload())
        time.sleep(.15)
        self.assertIsNone(preview.get(token,self.user));self.assertNotIn(token,preview.timers)

    def test_accounting_intake_with_real_identity_is_routed_to_safe_preview(self):
        before=self.snapshot()
        response=self.client.post(reverse('inbox_create'),{'receipt_mode':'accounting','qr':payload(nroDocRec='30718772563')})
        self.assertEqual(response.status_code,302);self.assertIn('/revision/prueba/',response.url);self.assertEqual(self.snapshot(),before)

    def test_accounting_post_stays_blocked_and_identifies_company_and_supplier(self):
        before=self.snapshot()
        response=self.client.post(reverse('document_create'),self.data(receiver_cuit='30718772563',issuer_cuit=self.customer.cuit))
        self.assertEqual(response.status_code,200);self.assertContains(response,'CUIT receptor leído: 30-71877256-3');self.assertContains(response,'Empresa / Unidad de negocio');self.assertContains(response,'Proveedores')
        self.assertEqual(self.snapshot(),before)

    def test_correct_identities_still_allow_explicit_human_approval(self):
        response=self.client.post(reverse('document_create'),self.data())
        self.assertEqual(response.status_code,302);self.assertEqual(Document.objects.count(),1);self.consistent()

    def test_pending_copy_can_be_retired_into_temporary_reading_without_touching_original(self):
        from .inbox import analyze
        raw=(ROOT/'qa_recepcion_integral/fixtures/digital_a_multialicuota.pdf').read_bytes()
        item=InboxItem.objects.create(file=SimpleUploadedFile('retirable-ficticia.pdf',raw),created_by=self.user);analyze(item)
        path=Path(item.file.path);before=self.snapshot();old_url=reverse('inbox_review_v1',args=[item.pk])
        response=self.client.post(old_url,{'receipt_action':'verify_only','retire_copy':'1'})
        self.assertEqual(response.status_code,302);self.assertIn('/revision/prueba/',response.url)
        self.assertFalse(path.exists());self.assertFalse(InboxItem.objects.exists());self.assertEqual(self.snapshot()[0][1:],before[0][1:]);self.assertEqual(self.snapshot()[1:],before[1:])
        self.assertEqual((ROOT/'qa_recepcion_integral/fixtures/digital_a_multialicuota.pdf').read_bytes(),raw)
        token=response.url.rstrip('/').split('/')[-1];self.assertEqual(preview.get(token,self.user)['file'],raw);self.assertEqual(self.client.get(old_url).url,response.url)

    def test_posted_receipt_cannot_be_retired(self):
        raw=(ROOT/'qa_recepcion_integral/fixtures/digital_a_multialicuota.pdf').read_bytes();doc=self.document()
        item=InboxItem.objects.create(file=SimpleUploadedFile('respaldo-ficticio.pdf',raw),created_by=self.user,document=doc)
        path=Path(item.file.path);before=self.snapshot()
        response=self.client.post(reverse('inbox_review_v1',args=[item.pk]),{'receipt_action':'verify_only','retire_copy':'1'})
        self.assertEqual(response.status_code,302);self.assertEqual(response.url,reverse('document_detail',args=[doc.pk]));self.assertTrue(path.exists());self.assertEqual(self.snapshot(),before)
