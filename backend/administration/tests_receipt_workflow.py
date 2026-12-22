import base64
import json
import tempfile
import uuid
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from suppliers.models import Supplier
from .inbox import parse_qr
from .models import Document, InboxItem, Operation
from .receipt_parse import parse_records
from .tests import Factory, fictitious_cuit
from .tests_receipts import payload, pdf


class ReceiptReadingTests(SimpleTestCase):
    def test_photo_upload_runs_document_reader_and_recovers_fiscal_qr(self):
        from pathlib import Path
        from .receipt_preview import analyze_bytes
        sample = Path(__file__).resolve().parents[2] / 'qa_recepcion_integral/fixtures/qr_valido.png'
        report = analyze_bytes(sample.read_bytes())
        self.assertEqual(report['status'], 'ok', report['issues'])
        self.assertEqual(report['qr_values']['number'], 77)
        self.assertTrue(any('fotografía' in page['method'] for page in report['pages']))

    def test_standard_base64_and_missing_optional_receiver(self):
        raw = json.loads(payload())
        raw.pop('nroDocRec')
        raw['extra'] = '>>>'  # Produces a literal plus in standard Base64.
        for padding in range(3):
            encoded = base64.b64encode(json.dumps({**raw, 'extra': ' ' * padding + '>>>'}).encode()).decode()
            if '+' in encoded:
                break
        self.assertIn('+', encoded)
        parsed = parse_qr('https://www.afip.gob.ar/fe/qr/?p=' + encoded)
        self.assertEqual(parsed['number'], 77)
        self.assertNotIn('receiver_cuit', parsed)

    def test_payment_terms_do_not_override_currency_and_due_date_is_explicit(self):
        result = parse_records([{'text': text} for text in (
            'Moneda: USD', 'Pago en pesos al tipo de cambio de la fecha',
            'Fecha de emisión: 05/11/2026', 'Vencimiento de pago: 19/11/2026',
        )])
        self.assertEqual(result['values']['currency'], 'USD')
        self.assertEqual(result['values']['date'], '2026-11-05')
        self.assertEqual(result['values']['due_date'], '2026-11-19')


class ReceiptDraftTests(Factory, TestCase):
    def setUp(self):
        self.prepare()
        self.client.force_login(self.user)
        self.manual = reverse('document_create') + '?flow=purchase'
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=media.name))

    def values(self, **changes):
        data = dict(key=str(uuid.uuid4()), flow='purchase', document_type='invoice', letter='A',
                    date=str(self.today), due_date=str(self.today), unit=self.unit.pk,
                    center=self.center.pk, supplier=self.supplier.pk, point_of_sale=1,
                    number=77, issuer_cuit=self.supplier.cuit, receiver_cuit=self.company.cuit,
                    currency='ARS', exchange_rate='1', net='100', discount='0',
                    vat='21', taxes='0', total='121', reviewed='on')
        return {**data, **changes}

    def test_draft_preserves_incomplete_values_and_refuses_stale_edits(self):
        before = Operation.objects.count()
        response = self.client.post(self.manual, {'receipt_action': 'save_draft',
                                     'flow': 'purchase', 'number': '00077', 'total': '12'})
        self.assertEqual(response.status_code, 302)
        item = InboxItem.objects.get()
        self.assertIsNone(item.document_id)
        self.assertEqual(item.draft['values']['number'], '00077')
        self.assertEqual(Operation.objects.count(), before)
        self.assertContains(self.client.get(response.url), 'value="12"')
        stale = self.client.post(response.url, {'receipt_action': 'save_draft', 'draft_revision': '0',
                                               'flow': 'purchase', 'total': '500'})
        self.assertContains(stale, 'El borrador cambió')
        item.refresh_from_db()
        self.assertEqual(item.draft['values']['total'], '12')

    def test_create_supplier_selects_it_without_losing_invoice_fields(self):
        number = fictitious_cuit(120)
        response = self.client.post(self.manual, {
            'receipt_action': 'create_supplier', 'flow': 'purchase', 'total': '121',
            'number': '77', 'new_supplier-cuit': number,
            'new_supplier-business_name': 'Proveedor nuevo de prueba', 'new_supplier-tax_condition': 'RI',
            'new_supplier-trade_name': 'Marca de prueba', 'new_supplier-email': 'ficticio@example.test',
            'new_supplier-address': 'Calle ficticia 1', 'new_supplier-phone': '0000000000',
        })
        self.assertEqual(response.status_code, 302)
        supplier = Supplier.objects.get(cuit=number)
        item = InboxItem.objects.get()
        self.assertEqual(item.draft['values']['supplier'], str(supplier.pk))
        self.assertEqual(item.draft['values']['total'], '121')
        self.assertEqual(supplier.trade_name, 'Marca de prueba')
        self.assertFalse(Document.objects.exists())

    def test_duplicate_cuit_offers_explicit_link(self):
        formatted = self.supplier.cuit[:2] + '-' + self.supplier.cuit[2:10] + '-' + self.supplier.cuit[10:]
        response = self.client.post(self.manual, {'receipt_action': 'create_supplier', 'flow': 'purchase',
                                                 'new_supplier-cuit': formatted, 'total': '121'})
        self.assertContains(response, 'Vincular proveedor existente')
        item = InboxItem.objects.get()
        self.assertFalse(item.draft['values']['supplier'])
        linked = self.client.post(reverse('inbox_review_v1', args=[item.pk]), {
            'receipt_action': 'link_supplier', 'flow': 'purchase', 'draft_revision': '1',
            'new_supplier-cuit': formatted, 'total': '121',
        })
        self.assertEqual(linked.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.draft['values']['supplier'], str(self.supplier.pk))
        self.assertEqual(Supplier.objects.count(), 1)

    def test_known_receiver_new_supplier_and_qr_correction_are_audited(self):
        supplier_cuit = fictitious_cuit(120)
        raw = payload(cuit=supplier_cuit, nroDocRec=self.company.cuit, fecha=str(self.today), importe=124)
        response = self.client.post(reverse('inbox_create'), {'receipt_mode': 'accounting', 'qr': raw})
        self.assertEqual(response.status_code, 302)
        item = InboxItem.objects.get()
        self.assertEqual(Supplier.objects.count(), 1)
        new = Supplier.objects.create(cuit=supplier_cuit, business_name='Proveedor confirmado por usuario')
        data = self.values(supplier=new.pk, issuer_cuit=supplier_cuit,
                           vat_base_4='100', vat_value_4='21')
        failed = self.client.post(response.url, data)
        self.assertContains(failed, 'La revisión no coincide con el QR')
        success = self.client.post(response.url, {**data, 'correction_reason': 'Cotejado con original ficticio'})
        self.assertEqual(success.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.document.total, Decimal('121'))
        self.assertEqual(item.qr, raw)
        self.assertEqual(item.revisions.get(action='reading').payload['qr_values']['total'], '124')
        confirmed = item.revisions.get(action='confirmed').payload
        self.assertEqual(confirmed['fiscal_breakdown']['vat_lines'][0]['rate'], '21')
        self.assertEqual(confirmed['values']['correction_reason'], 'Cotejado con original ficticio')

    def test_unreadable_pdf_and_invalid_qr_leave_original_available_for_manual_entry(self):
        original = pdf()
        response = self.client.post(reverse('inbox_create'), {
            'receipt_mode': 'accounting', 'file': SimpleUploadedFile('ficticia.pdf', original),
            'qr': 'QR inválido',
        })
        self.assertEqual(response.status_code, 302)
        item = InboxItem.objects.get()
        self.assertFalse(item.document_id)
        self.assertTrue(self.client.post(response.url, self.values()).status_code == 302)
        with item.file.open('rb') as stream:
            self.assertEqual(stream.read(), original)
        self.assertEqual(item.revisions.filter(action='confirmed').count(), 1)
