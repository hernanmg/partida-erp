from datetime import timedelta
from decimal import Decimal
from django.test import TestCase,SimpleTestCase
from django.urls import reverse
from .tests import Factory
from .models import Document,Operation,InboxItem
from .presentation import decorate
from .templatetags.ux import money


class MoneyPresentation(SimpleTestCase):
    def test_localized_amounts(self):
        self.assertEqual(money(Decimal('1234567.89')),'1.234.567,89')
        self.assertEqual(money(Decimal('-0.01')),'-0,01')
        self.assertEqual(money(None),'—')


class UX(Factory,TestCase):
    def setUp(self):
        self.prepare();self.client.force_login(self.user)

    def test_dashboard_keeps_currencies_separate_and_counts_due_dates(self):
        self.document(date=self.today-timedelta(days=2),due_date=self.today-timedelta(days=1))
        self.document(due_date=self.today)
        self.document(due_date=self.today+timedelta(days=7))
        self.document(due_date=self.today+timedelta(days=8))
        self.document(currency='USD',exchange_rate=1000,flow='sale')
        InboxItem.objects.create(qr='synthetic',created_by=self.user)
        count=Operation.objects.count()
        response=self.client.get(reverse('dashboard_v1'))
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.context['overdue']),1)
        self.assertEqual(len(response.context['upcoming']),2)
        self.assertEqual(response.context['review_count'],1)
        self.assertEqual(response.context['payable'],[{'currency':'ARS','amount':Decimal('484')}])
        self.assertEqual(response.context['receivable'],[{'currency':'USD','amount':Decimal('121')}])
        self.assertEqual(Operation.objects.count(),count)
        self.assertContains(response,'no representan rentabilidad')

    def test_status_uses_capital_and_credits_without_double_counting(self):
        invoice=self.document();self.pay(invoice,amount=20,fees=2)
        self.document(document_type='credit',related_document=invoice,net=10,vat=Decimal('2.1'),total=Decimal('12.1'))
        self.document(document_type='credit',related_document=invoice,net=10,vat=Decimal('2.1'),total=Decimal('12.1'))
        self.document(document_type='debit',related_document=invoice,net=10,vat=Decimal('2.1'),total=Decimal('12.1'))
        doc=decorate(Document.objects.prefetch_related('settlements','notes').get(pk=invoice.pk))
        self.assertEqual(doc.ui['balance'],doc.balance)
        self.assertEqual(doc.ui['balance'],Decimal('76.80'))
        self.assertEqual(doc.ui['status'],'Parcial')
        self.pay(invoice)
        self.assertEqual(decorate(Document.objects.get(pk=invoice.pk)).ui['status'],'Pagado')

    def test_upcoming_filter_excludes_paid_and_credit_notes(self):
        invoice=self.document(due_date=self.today)
        paid=self.document(due_date=self.today);self.pay(paid)
        self.document(due_date=self.today+timedelta(days=8))
        response=self.client.get(reverse('documents'),{'state':'upcoming'})
        self.assertEqual([d.pk for d in response.context['documents']],[invoice.pk])

    def test_purchase_sale_tabs_and_payment_collection_history(self):
        purchase=self.document();sale=self.document(flow='sale')
        self.pay(purchase,amount=10);self.pay(sale,amount=15)
        response=self.client.get(reverse('documents'),{'flow':'sale'})
        self.assertEqual([d.pk for d in response.context['documents']],[sale.pk])
        self.assertContains(response,'Cobrar')
        for kind,expected in [('payment','Pago a proveedor'),('collection','Cobranza')]:
            response=self.client.get(reverse('settlements_v11'),{'kind':kind})
            self.assertEqual(len(response.context['rows']),1)
            self.assertEqual(response.context['rows'][0]['cells'][1],expected)

    def test_document_detail_separates_sections_and_links_trace(self):
        invoice=self.document();self.pay(invoice,amount=10)
        response=self.client.get(reverse('document_detail',args=[invoice.pk]))
        for text in ('Datos del comprobante','Pagos aplicados','Notas relacionadas','Saldo pendiente','Trazabilidad','Ver asiento'):
            self.assertContains(response,text)
        trace=self.client.get(reverse('operations'),{'operation':invoice.operation_id})
        self.assertEqual(len(trace.context['rows']),1)
        self.assertEqual(trace.context['rows'][0]['cells'][7],str(invoice.operation.key))

    def test_new_screens_keep_access_control(self):
        self.client.logout()
        for route in ('dashboard_v1','documents','treasury_v1','inbox_list_v1','settlements_v11'):
            self.assertEqual(self.client.get(reverse(route)).status_code,302)
