"""Representative local documents, real OCR/QR decoding and guarded accounting review."""
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal
import json,tempfile,uuid,hashlib,base64
from unittest.mock import patch
from django.test import SimpleTestCase,TestCase,override_settings,Client
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from .tests import Factory
from .models import InboxItem,Document,Operation
from .receipt_runtime import pdf,image
from .receipt_review import assemble
from .receipt_parse import parse_records
from .inbox import parse_qr,qr_data,analyze

ROOT=Path(__file__).resolve().parents[2]
FIXTURES=ROOT/'qa_recepcion_integral/fixtures'
MANIFEST=json.loads((FIXTURES/'manifest.json').read_text(encoding='utf-8'))
NUMERIC={'point_of_sale','number','exchange_rate','net','discount','vat','taxes','total'}

class RepresentativeDocuments(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.results={}
        for fixture in MANIFEST:
            item=SimpleNamespace(file=SimpleNamespace(path=str(FIXTURES/fixture['file'])),qr='',suggestions={})
            cls.results[fixture['file']]=assemble(item,password=fixture.get('password',''))

    def test_all_representative_fields_match_expected_without_transcription(self):
        for fixture in MANIFEST:
            with self.subTest(file=fixture['file']):
                result=self.results[fixture['file']]
                self.assertEqual(result['status'],'ok');self.assertFalse(result['conflicts'])
                for key,expected in fixture['expected'].items():
                    self.assertIn(key,result['initial'])
                    actual=result['initial'][key]
                    self.assertEqual(Decimal(str(actual)),Decimal(str(expected)),key) if key in NUMERIC else self.assertEqual(str(actual),str(expected),key)

    def test_actual_ocr_used_for_scans_and_rotated_scan(self):
        for name in ('escaneada_a.pdf','escaneada_girada.pdf'):
            self.assertTrue(any(page['method']=='OCR local' for page in self.results[name]['pages']))
            self.assertEqual(Decimal(self.results[name]['initial']['vat']),Decimal('162.75'))
            self.assertEqual({Decimal(row['rate']) for row in self.results[name]['vat_breakdown']},{Decimal('21'),Decimal('10.5')})

    def test_invoice_number_is_not_confused_with_cuit_in_parallel_columns(self):
        rows=[dict(text='CUIT: 30-00000003-1 FAR Nº: 00003 - 00000077 A')]
        result=parse_records(rows)
        self.assertEqual(result['values']['point_of_sale'],'3');self.assertEqual(result['values']['number'],'77')

    def test_multiple_rates_and_bases_preserved(self):
        rows=self.results['digital_a_multialicuota.pdf']['vat_breakdown']
        self.assertEqual({Decimal(row['rate']) for row in rows},{Decimal('21'),Decimal('10.5')})
        self.assertEqual(sum(Decimal(row['amount']) for row in rows),Decimal('162.75'))
        self.assertEqual(sum(Decimal(row['base']) for row in rows),Decimal('950'))

    def test_owner_restrictions_do_not_require_password_and_user_password_is_legitimate(self):
        self.assertEqual(self.results['restricciones_sin_clave.pdf']['status'],'ok')
        self.assertEqual(pdf(FIXTURES/'protegida_abrir.pdf')['status'],'password_required')
        self.assertEqual(pdf(FIXTURES/'protegida_abrir.pdf','incorrecta-de-prueba')['status'],'password_required')
        result=self.results['protegida_abrir.pdf'];self.assertEqual(result['status'],'ok')
        self.assertNotIn('Prueba-local-2026',json.dumps(result))

    def test_unknown_values_stay_unknown_and_inferences_are_explicit(self):
        result=parse_records([{'text':'Importe Total: 100,00'}])
        for key in ('net','discount','vat','taxes'):self.assertNotIn(key,result['values'])
        self.assertEqual(self.results['digital_c.pdf']['fields']['vat']['kind'],'inferred')
        self.assertEqual(Decimal(self.results['digital_c.pdf']['initial']['vat']),0)

    def test_bad_and_blank_pdfs_are_not_password_errors(self):
        for name in ('danada.pdf','escaneo_vacio.pdf'):
            result=pdf(FIXTURES/name)
            self.assertEqual(result['status'],'unreadable');self.assertNotIn('contraseña',result['error'])

    def test_qr_images_photo_rotation_inversion_and_invalid_content(self):
        for name in ('qr_valido.png','qr_invertido.png','qr_girado.png','foto_factura.jpg'):
            result=image((FIXTURES/name).read_bytes());self.assertEqual(len(result['qr_codes']),1,name)
            self.assertEqual(parse_qr(result['qr_codes'][0])['number'],77)
        result=image((FIXTURES/'qr_invalido.png').read_bytes())
        self.assertEqual(len(result['qr_codes']),1)
        with self.assertRaises(ValidationError):parse_qr(result['qr_codes'][0])
        self.assertEqual(image((FIXTURES/'imagen_sin_qr.jpg').read_bytes())['qr_codes'],[])

    def test_legacy_leading_zero_identifiers_recovered_without_rewriting_amounts(self):
        from .tests_receipts import payload
        raw=payload().replace('"ptoVta": 1','"ptoVta": 00001').replace('"tipoCmp": 1','"tipoCmp": 001')
        self.assertTrue(qr_data(raw)[1]);self.assertEqual(parse_qr(raw)['point_of_sale'],1)
        with self.assertRaises(ValidationError):parse_qr(raw.replace('"importe": 121','"importe": 00121'))
        with self.assertRaises(ValidationError):parse_qr(raw.replace('"importe": 121','"importe": -121'))

    def test_mathematical_and_tax_base_contradictions_are_detected(self):
        rows=[dict(text=line) for line in ('Neto antes de descuento: 100,00','Descuento: 0,00','IVA: 21,00','Otros impuestos: 0,00','Importe Total: 121,01')]
        result=parse_records(rows);self.assertTrue(any(issue['code']=='totals_mismatch' for issue in result['issues']))
        table={'rows':[['Alicuota','Base imponible','Importe IVA'],['21%','100,00','30,00']]}
        result=parse_records([],tables=[table]);self.assertTrue(any(issue['code']=='vat_math' for issue in result['issues']))

class ReceiptEngineWorkflow(Factory,TestCase):
    def setUp(self):
        self.prepare();self.client.force_login(self.user)
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        override=override_settings(MEDIA_ROOT=folder.name);override.enable();self.addCleanup(override.disable)

    def upload(self,name,**extra):
        data={'file':SimpleUploadedFile(name,(FIXTURES/name).read_bytes(),content_type='application/pdf')};data.update(extra)
        response=self.client.post(reverse('inbox_create'),data);self.assertEqual(response.status_code,302)
        return InboxItem.objects.latest('id'),response.url

    def data(self,**extra):
        values=dict(key=str(uuid.uuid4()),date='2026-11-04',unit=self.unit.pk,center=self.center.pk,flow='purchase',document_type='invoice',letter='A',supplier=self.supplier.pk,point_of_sale=3,number=77,due_date='2026-11-14',currency='ARS',exchange_rate='1',net='1000',discount='50',vat='162.75',taxes='10',total='1122.75',issuer_cuit=self.supplier.cuit,receiver_cuit=self.company.cuit,reviewed='on')
        values.update(extra);return values

    def test_embedded_qr_requires_human_approval_and_matching_fields(self):
        item,url=self.upload('digital_a_multialicuota.pdf');before=Operation.objects.count()
        self.assertFalse(item.qr);self.assertTrue(item.suggestions['qr_raw']);self.assertFalse(Document.objects.exists())
        self.assertEqual(self.client.post(url,self.data(reviewed='')).status_code,200);self.assertFalse(Document.objects.exists())
        response=self.client.post(url,self.data(number=78));self.assertContains(response,'no coincide con el QR');self.assertFalse(Document.objects.exists())
        self.assertEqual(self.client.post(url,self.data()).status_code,302);self.assertEqual(Document.objects.count(),1);self.assertEqual(Operation.objects.count(),before+1)
        self.assertEqual(self.client.post(url,self.data()).status_code,302);self.assertEqual(Document.objects.count(),1);self.consistent()

    def test_password_retry_does_not_store_password_or_change_file(self):
        item,url=self.upload('protegida_abrir.pdf');self.assertTrue(item.suggestions['password_required']);file_hash=hashlib.sha256(Path(item.file.path).read_bytes()).hexdigest()
        response=self.client.post(url,{'receipt_action':'reread','pdf_password':'Prueba-local-2026'});self.assertEqual(response.status_code,302)
        item.refresh_from_db();self.assertFalse(item.suggestions['password_required']);self.assertEqual(item.suggestions['status'],'ok');self.assertNotIn('Prueba-local-2026',json.dumps(item.suggestions))
        self.assertEqual(file_hash,hashlib.sha256(Path(item.file.path).read_bytes()).hexdigest());self.assertFalse(Document.objects.exists())

    def test_source_conflict_blocks_posting_until_explicit_choice_with_reason(self):
        from .tests_receipts import payload
        item,url=self.upload('digital_b_descuento.pdf')
        # A different PDF total versus its sole QR; original file remains unchanged.
        with patch('administration.receipt_runtime.pdf',return_value={'status':'ok','values':{'total':'1088'},'fields':{'total':dict(value='1088',kind='found',source='PDF')},'qr_codes':[MANIFEST[1]['qr']]}):analyze(item)
        item.refresh_from_db();self.assertTrue(item.suggestions['source_conflict'])
        response=self.client.post(url,self.data());self.assertContains(response,'Elija y confirme la fuente');self.assertFalse(Document.objects.exists())
        response=self.client.post(url,{'receipt_action':'choose_source','receipt_source':'pdf','receipt_reason':''});self.assertEqual(response.status_code,302);item.refresh_from_db();self.assertTrue(item.suggestions['source_conflict'])
        with patch('administration.receipt_runtime.pdf',return_value={'status':'ok','values':{'total':'1088'},'fields':{'total':dict(value='1088',kind='found',source='PDF')},'qr_codes':[MANIFEST[1]['qr']]}):
            response=self.client.post(url,{'receipt_action':'choose_source','receipt_source':'pdf','receipt_reason':'Contrastado con el original ficticio'})
        item.refresh_from_db();self.assertFalse(item.suggestions['source_conflict']);self.assertEqual(item.suggestions['source_choice']['by'],self.user.pk);self.assertEqual(item.suggestions['initial']['total'],'1088');self.assertFalse(Document.objects.exists())

    def test_cannot_disable_valid_qr_without_a_real_source_conflict(self):
        item,url=self.upload('digital_a_multialicuota.pdf')
        self.assertEqual(self.client.post(url,{'receipt_action':'choose_source','receipt_source':'pdf','receipt_reason':'Anular controles de QR'}).status_code,403)
        item.refresh_from_db();self.assertFalse(item.suggestions['source_choice'])

    def test_two_distinct_invoices_in_one_pdf_cannot_be_approved(self):
        item,url=self.upload('dos_facturas.pdf');self.assertTrue(item.suggestions['qr_conflict'])
        response=self.client.post(url,self.data());self.assertContains(response,'comprobantes distintos');self.assertFalse(Document.objects.exists())

    def test_qr_endpoint_requires_authentication_csrf_and_valid_fiscal_data(self):
        url=reverse('inbox_decode_qr')
        self.assertEqual(Client().post(url,{'raw':MANIFEST[0]['qr']}).status_code,302)
        csrf_client=Client(enforce_csrf_checks=True);csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(url,{'raw':MANIFEST[0]['qr']}).status_code,403)
        before=InboxItem.objects.count()
        for name,status in [('qr_valido.png',200),('qr_invalido.png',400),('imagen_sin_qr.jpg',400)]:
            response=self.client.post(url,{'image':SimpleUploadedFile(name,(FIXTURES/name).read_bytes())});self.assertEqual(response.status_code,status,name)
        self.assertEqual(InboxItem.objects.count(),before);self.assertFalse(Document.objects.exists())
