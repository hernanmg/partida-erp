import base64,json
from pathlib import Path
from django.test import SimpleTestCase,TestCase
from django.urls import reverse
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from .tests import Factory
from .tests_receipts import payload
from .inbox import parse_qr
from .receipt_runtime import image, document_bytes
from .receipt_preview import analyze_bytes
from .qr_status import inspect_codes
from .models import InboxItem,Document,Operation
ROOT=Path(__file__).resolve().parents[2]
FIX=ROOT/'qa_qr_20261120'

class FiscalQRFormats(SimpleTestCase):
 def test_dni_is_accepted_without_inventing_a_cuit(self):
  values=parse_qr(payload(tipoDocRec=96,nroDocRec=12345678));self.assertEqual(values['number'],77);self.assertNotIn('receiver_cuit',values)
 def test_optional_receiver_and_consumer(self):
  values=json.loads(payload());values.pop('nroDocRec');self.assertNotIn('receiver_cuit',parse_qr(json.dumps(values)))
  self.assertNotIn('receiver_cuit',parse_qr(payload(tipoDocRec=99,nroDocRec=0)))
 def test_both_fiscal_hosts_padding_and_url_encoding(self):
  from urllib.parse import quote
  raw=base64.b64encode(payload().encode()).decode()
  for host in ['www.arca.gob.ar','arca.gob.ar','www.afip.gob.ar','afip.gob.ar']:
   for content in [raw,raw.rstrip('='),quote(raw,safe='')]:self.assertEqual(parse_qr('https://'+host+'/fe/qr/?p='+content)['number'],77)
 def test_invalid_host_path_parameters_and_auth_are_rejected(self):
  raw=base64.b64encode(payload().encode()).decode()
  for url in ['https://evil.example/fe/qr/?p='+raw,'https://www.arca.gob.ar/otra/?p='+raw,'https://user@www.arca.gob.ar/fe/qr/?p='+raw,'https://www.arca.gob.ar/fe/qr/?p='+raw+'&p='+raw]:
   with self.assertRaises(ValidationError):parse_qr(url)
  for changes in [{'codAut':'123'},{'tipoCodAut':'X'}]:
   with self.assertRaises(ValidationError):parse_qr(payload(**changes))
 def test_stages_distinguish_no_code_decode_and_invalid_fiscal_data(self):
  self.assertEqual(inspect_codes([])[0]['stage'],'detection')
  self.assertEqual(inspect_codes([],{'detected':True})[0]['stage'],'decode')
  self.assertEqual(inspect_codes(['https://example.org/no-fiscal'])[0]['stage'],'fiscal')
  self.assertEqual(inspect_codes([payload()])[0]['stage'],'validated')
  self.assertEqual(inspect_codes([payload(),payload(nroCmp=78)])[0]['stage'],'conflict')

class ActualFileQRReading(SimpleTestCase):
 @classmethod
 def setUpClass(cls):
  super().setUpClass();cls.images={};cls.pdfs={}
  for row in json.loads((FIX/'manifest.json').read_text()):cls.images[row['file']]=image((FIX/row['file']).read_bytes())
  for name in ['pdf_vector.pdf','pdf_discrepancia.pdf','pdf_qr_pequeno_y_comercial.pdf','pdf_mismo_texto_dos_qr.pdf','pdf_escaneado.pdf']:cls.pdfs[name]=analyze_bytes((FIX/name).read_bytes())
 def test_real_decoders_on_jpg_png_sizes_rotation_contrast_and_inversion(self):
  for row in json.loads((FIX/'manifest.json').read_text()):
   with self.subTest(file=row['file']):
    result=self.images[row['file']];status,_=inspect_codes(result.get('qr_codes',[]),result.get('qr_detection'))
    self.assertEqual(status['validated']==1,row['valid'],(row['file'],status['stage']))
 def test_pdf_vector_qr_embedded_qr_and_scanned_page(self):
  for name in ['pdf_vector.pdf','pdf_qr_pequeno_y_comercial.pdf','pdf_escaneado.pdf']:
   with self.subTest(file=name):self.assertEqual(self.pdfs[name]['qr_values']['number'],77);self.assertEqual(self.pdfs[name]['qr_diagnostic']['stage'],'validated')
 def test_same_text_on_two_pages_never_hides_a_second_distinct_qr(self):
  self.assertTrue(self.pdfs['pdf_mismo_texto_dos_qr.pdf']['qr_conflict'])
 def test_pdf_and_qr_differences_remain_visible_and_require_human_review(self):
  result=self.pdfs['pdf_discrepancia.pdf'];self.assertTrue(result['source_conflict']);self.assertEqual(result['pdf_values']['total'],'122.00');self.assertEqual(result['qr_values']['total'],'121');self.assertTrue(result['conflicts'])

class QRInterfaceEndpoints(Factory,TestCase):
 def setUp(self):self.prepare();self.client.force_login(self.user)
 def counts(self):return [m.objects.count() for m in [InboxItem,Document,Operation]]
 def test_image_decode_populates_values_without_writing_receipts(self):
  before=self.counts();r=self.client.post(reverse('inbox_decode_qr'),{'image':SimpleUploadedFile('ficticia-dni.jpg',(FIX/'b_dni_420.jpg').read_bytes(),content_type='image/jpeg')})
  self.assertEqual(r.status_code,200);self.assertTrue(r.json()['valid']);self.assertEqual(r.json()['values']['number'],77);self.assertNotIn('receiver_cuit',r.json()['values']);self.assertEqual(self.counts(),before)
 def test_multiple_native_candidates_choose_fiscal_not_first_promotional(self):
  r=self.client.post(reverse('inbox_decode_qr'),{'raws':json.dumps(['https://example.org',payload()])});self.assertEqual(r.status_code,200);self.assertEqual(r.json()['values']['number'],77)
 def test_two_invoices_invalid_and_blank_images_get_distinct_errors(self):
  r=self.client.post(reverse('inbox_decode_qr'),{'raws':json.dumps([payload(),payload(nroCmp=78)])});self.assertEqual(r.status_code,409);self.assertEqual(r.json()['stage'],'conflict')
  r=self.client.post(reverse('inbox_decode_qr'),{'image':SimpleUploadedFile('no-fiscal.png',(FIX/'no_fiscal.png').read_bytes())});self.assertEqual(r.status_code,400);self.assertEqual(r.json()['stage'],'fiscal')
  r=self.client.post(reverse('inbox_decode_qr'),{'image':SimpleUploadedFile('sin-qr.png',(FIX/'sin_qr.png').read_bytes())});self.assertEqual(r.status_code,400);self.assertEqual(r.json()['stage'],'detection')
 def test_safe_preview_has_stages_and_no_accounting_side_effects(self):
  before=self.counts();r=self.client.post(reverse('inbox_create'),{'receipt_mode':'verify','qr':payload()})
  self.assertEqual(r.status_code,302);page=self.client.get(r.url);self.assertContains(page,'Estado del QR');self.assertContains(page,'Detección');self.assertContains(page,'Decodificación');self.assertEqual(self.counts(),before)
