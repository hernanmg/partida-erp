"""Fictitious receipts only; uses the guarded isolated test database on 55433."""
import base64
import json
import tempfile
import uuid
from io import BytesIO
from unittest.mock import patch
from django.test import TestCase, SimpleTestCase, override_settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from .tests import Factory, fictitious_cuit
from .models import Document, InboxItem, Operation
from .inbox import parse_qr, analyze
from .pdf_suggestions import parse_text, extract_pdf

def pdf(lines=(), encrypted=False, pages=1):
    writer=PdfWriter()
    for _ in range(pages):
        page=writer.add_blank_page(width=600,height=800)
        if lines:
            font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
            page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
            content=DecodedStreamObject();content.set_data(('BT /F1 12 Tf 14 TL 30 750 Td '+' '.join('('+line+') Tj T*' for line in lines)+' ET').encode())
            page[NameObject('/Contents')]=writer._add_object(content)
    if encrypted: writer.encrypt('test-only')
    buffer=BytesIO();writer.write(buffer);return buffer.getvalue()

def payload(**changes):
    data=dict(tipoCmp=1,fecha='2026-11-04',cuit=fictitious_cuit(3),nroDocRec=fictitious_cuit(1),ptoVta=1,nroCmp=77,moneda='PES',ctz=1,importe=121)
    data.update(changes);return json.dumps(data)

class ReceiptParsing(SimpleTestCase):
    def test_native_fiscal_url_and_all_supported_types(self):
        from .inbox import TYPES
        for code,(kind,letter) in TYPES.items():
            with self.subTest(code=code):
                result=parse_qr(payload(tipoCmp=code));self.assertEqual((result['document_type'],result['letter']),(kind,letter))
        encoded=base64.urlsafe_b64encode(payload().encode()).decode()
        self.assertEqual(parse_qr('https://www.arca.gob.ar/fe/qr/?p='+encoded)['number'],77)

    def test_qr_rejects_invalid_fields(self):
        for change in [dict(ptoVta=True),dict(ptoVta=1.5),dict(ptoVta=0),dict(ptoVta=100000),dict(nroCmp=100000000),dict(nroCmp=-1),dict(fecha='2026-02-30'),dict(fecha='2026-1-1'),dict(cuit='30123456789'),dict(nroDocRec='20111111111'),dict(importe=-1),dict(importe=0),dict(importe='NaN'),dict(importe='1.001'),dict(moneda='EUR'),dict(ctz=0),dict(ctz=2),dict(tipoDocRec=96),dict(tipoCmp=999)]:
            with self.subTest(change=change),self.assertRaises(ValidationError):parse_qr(payload(**change))
        for raw in ['[]','null','bad','x'*16385,'https://www.afip.gob.ar.evil.test/?p=abc','https://example.test/?p=abc']:
            with self.subTest(raw=raw[:30]),self.assertRaises(ValidationError):parse_qr(raw)

    def test_foreign_currency_requires_valid_rate(self):
        result=parse_qr(payload(moneda='DOL',ctz='1234.56789'))
        self.assertEqual(result['currency'],'USD');self.assertEqual(result['exchange_rate'],'1234.56789')
        for key in ('moneda','ctz'):
            data=json.loads(payload());data.pop(key)
            with self.assertRaises(ValidationError):parse_qr(json.dumps(data))
        values,_=parse_text('Moneda: USD\nCotizacion: 1234,56789')
        self.assertEqual(values['currency'],'USD');self.assertEqual(values['exchange_rate'],'1234.56789')

    def test_partial_pdf_keeps_fields_without_known_type(self):
        values,_=parse_text('Documento desconocido\nPunto de Venta: 1 Comp. Nro: 77\nImporte Total: $ 1.234,56')
        self.assertEqual(values['number'],'77');self.assertEqual(values['total'],'1234.56');self.assertNotIn('document_type',values)

    def test_never_infers_missing_amounts_or_zero_taxes(self):
        values,_=parse_text('FACTURA C\nImporte Total: $ 100,00')
        self.assertEqual(values['total'],'100.00')
        for key in ('net','discount','vat','taxes'):self.assertNotIn(key,values)

    def test_iva_rates_are_not_amounts_and_lines_sum(self):
        values,_=parse_text('IVA 21%: $ 21,00\nIVA 10,5%: $ 10,50\nIVA Total: $ 31,50')
        self.assertEqual(values['vat'],'31.50')
        values,warnings=parse_text('IVA 21%')
        self.assertNotIn('vat',values);self.assertTrue(warnings)
        values,warnings=parse_text('IVA 21%: 21,00\nIVA 21%: 21,00')
        self.assertNotIn('vat',values);self.assertTrue(warnings)
        values,warnings=parse_text('IVA 21%: 21,00\nIVA 10,5%')
        self.assertNotIn('vat',values);self.assertTrue(warnings)

    def test_ambiguous_invalid_amounts_cuits_dates_not_proposed(self):
        values,warnings=parse_text('Importe Neto: 1.234\nImporte Total: -50,00\nCUIT Emisor: 30123456789\nFecha: 31/02/2026')
        for key in ('net','total','issuer_cuit','date'):self.assertNotIn(key,values)
        self.assertGreaterEqual(len(warnings),4)

    def test_discount_requires_explicit_pre_discount_net(self):
        values,warnings=parse_text('Importe Neto: 90,00\nDescuento: 10,00\nIVA: 18,90\nTotal: 108,90')
        self.assertEqual(values['discount'],'10.00');self.assertNotIn('net',values);self.assertTrue(warnings)
        values,_=parse_text('Neto antes de descuento: 100,00\nDescuento: 10,00\nIVA: 18,90\nOtros impuestos: 0,00\nTotal: 108,90')
        self.assertEqual(values['net'],'100.00')

    def test_inconsistent_and_conflicting_totals_warn(self):
        values,warnings=parse_text('Importe Neto: 100,00\nDescuento: 0,00\nIVA: 21,00\nOtros impuestos: 0,00\nTotal: 150,00')
        self.assertTrue(any('no concilian' in x for x in warnings))
        values,warnings=parse_text('Importe Total: 121,00\nImporte Total: 122,00')
        self.assertNotIn('total',values);self.assertTrue(warnings)

    def test_encrypted_scanned_and_long_pdf_have_clear_limits(self):
        with tempfile.TemporaryDirectory() as folder:
            from pathlib import Path
            path=Path(folder)/'test.pdf'
            for data,message in [(pdf(encrypted=True),'contraseña'),(pdf(),'escaneo'),(pdf(pages=11),'10 páginas')]:
                path.write_bytes(data)
                with self.assertRaisesRegex(ValueError,message):extract_pdf(path)

class ReceiptWorkflow(Factory,TestCase):
    def setUp(self):
        self.prepare();self.client.force_login(self.user)
        self.media=tempfile.TemporaryDirectory();self.addCleanup(self.media.cleanup)
        self.override=override_settings(MEDIA_ROOT=self.media.name);self.override.enable();self.addCleanup(self.override.disable)

    def data(self,**changes):
        values=dict(key=str(uuid.uuid4()),date=str(self.today),unit=self.unit.pk,center=self.center.pk,flow='purchase',document_type='invoice',letter='A',supplier=self.supplier.pk,point_of_sale=1,number=77,due_date=str(self.today),currency='ARS',exchange_rate='1',net='100',discount='0',vat='21',taxes='0',total='121',issuer_cuit=self.supplier.cuit,receiver_cuit=self.company.cuit,reviewed='on')
        values.update(changes);return values

    def qr(self):return payload(fecha=str(self.today),cuit=self.supplier.cuit,nroDocRec=self.company.cuit)

    def test_invalid_qr_upload_returns_error_without_inbox_or_accounting(self):
        count=Operation.objects.count()
        response=self.client.post(reverse('inbox_create'),{'qr':'not a fiscal QR'})
        self.assertContains(response,'No se recibió el comprobante');self.assertFalse(InboxItem.objects.exists());self.assertFalse(Document.objects.exists());self.assertEqual(Operation.objects.count(),count)

    def test_missing_pdf_values_are_blank_on_review(self):
        response=self.client.post(reverse('inbox_create'),{'file':SimpleUploadedFile('partial.pdf',pdf(['Importe Total: $ 121,00']))})
        self.assertEqual(response.status_code,302);item=InboxItem.objects.get()
        response=self.client.get(response.url)
        self.assertContains(response,'No identificado');self.assertContains(response,'Completar manualmente')
        for key in ('net','discount','vat','taxes','date','document_type'):
            self.assertIsNone(response.context['form'][key].value(),key)
        self.assertFalse(item.document_id);self.assertFalse(Document.objects.exists())

    def test_pdf_qr_conflict_shown_and_never_auto_accounts(self):
        response=self.client.post(reverse('inbox_create'),{'qr':self.qr(),'file':SimpleUploadedFile('conflict.pdf',pdf(['Importe Total: $ 122,00']))})
        self.assertEqual(response.status_code,302);item=InboxItem.objects.get()
        self.assertEqual(item.suggestions['pdf_values']['total'],'122.00');self.assertEqual(item.suggestions['initial']['total'],'121')
        self.assertTrue(item.suggestions['conflicts']);response=self.client.get(response.url)
        self.assertContains(response,'Hay diferencias entre el PDF y el QR');self.assertFalse(Document.objects.exists())

    def test_pdf_qr_complete_human_approval_and_idempotence(self):
        lines=['FACTURA A','Punto de Venta: 1 Comp. Nro: 77',str(self.supplier.cuit),'CUIT: '+str(self.company.cuit),self.today.strftime('%d/%m/%Y'),'Importe Neto: $ 100,00','Descuento: $ 0,00','IVA 21%: $ 21,00','Otros impuestos: $ 0,00','Importe Total: $ 121,00']
        response=self.client.post(reverse('inbox_create'),{'qr':self.qr(),'file':SimpleUploadedFile('complete.pdf',pdf(lines))})
        self.assertEqual(response.status_code,302);item=InboxItem.objects.get();self.assertFalse(item.suggestions['conflicts']);self.assertFalse(Document.objects.exists())
        self.assertEqual(item.suggestions['rows'][0]['value'],'Factura')
        before=Operation.objects.count();url=response.url
        self.assertEqual(self.client.get(reverse('inbox_file',args=[item.pk])).status_code,200)
        response=self.client.post(url,self.data(reviewed=''));self.assertEqual(response.status_code,200);self.assertFalse(Document.objects.exists());self.assertEqual(Operation.objects.count(),before)
        response=self.client.post(url,self.data());self.assertEqual(response.status_code,302);item.refresh_from_db();self.assertTrue(item.document_id)
        self.assertEqual(Document.objects.count(),1);self.assertEqual(Operation.objects.count(),before+1)
        self.assertEqual(self.client.post(url,self.data()).status_code,302);self.assertEqual(Document.objects.count(),1);self.consistent()

    def test_broken_pdf_keeps_manual_path_and_diagnostic(self):
        with self.assertLogs('administration.inbox',level='WARNING') as captured:
            response=self.client.post(reverse('inbox_create'),{'file':SimpleUploadedFile('broken.pdf',b'%PDF-broken')})
        self.assertEqual(response.status_code,302);item=InboxItem.objects.get();self.assertIn('dañado',item.warnings)
        self.assertIn('exception=',captured.output[0]);self.assertNotIn('broken.pdf',captured.output[0]);self.assertFalse(Document.objects.exists())

    def test_upload_layout_and_local_fallback_assets(self):
        response=self.client.get(reverse('inbox_create'))
        self.assertContains(response,'receipt-columns');self.assertContains(response,'vendor/jsQR-1.4.0.js');self.assertContains(response,'id="read" disabled');self.assertNotContains(response,'new BarcodeDetector(')

    def test_anonymous_cannot_upload_or_read_original(self):
        self.client.logout();self.assertEqual(self.client.get(reverse('inbox_create')).status_code,302)
        self.assertEqual(self.client.get(reverse('inbox_file',args=[999])).status_code,302)
