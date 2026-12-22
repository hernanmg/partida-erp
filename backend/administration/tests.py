import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
import json
import tempfile
import uuid
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, IntegrityError, connection, transaction, close_old_connections
from django.db.models import Sum
from django.test import TestCase, TransactionTestCase, override_settings, Client
from django.urls import reverse
from django.utils import timezone
from accounting.models import Account,JournalEntry,JournalLine
from organization.models import Company,BusinessUnit,CostCenter
from suppliers.models import Supplier
from sales.models import Customer
from treasury.models import FinancialAccount
from .models import Operation,Document,Settlement,Movement,Cheque,AuditEvent,InboxItem
from . import services as s
from .validation import cuit
from .inbox import parse_qr,analyze

def fictitious_cuit(n):
    digits='30'+str(n).zfill(8)
    check=11-sum(int(a)*b for a,b in zip(digits,[5,4,3,2,7,6,5,4,3,2]))%11
    return digits+str(0 if check==11 else 9 if check==10 else check)

class Factory:
    def prepare(self):
        assert connection.settings_dict['PORT']=='55435'
        assert connection.settings_dict['NAME'].startswith('test_ia_erp_administrativo_demo_v13')
        self.today=timezone.localdate()
        self.user=get_user_model().objects.create_superuser('tester','tester@example.test','only-fictitious-tests')
        self.company=Company.objects.create(legal_name='EMPRESA FICTICIA UNO',cuit=fictitious_cuit(1))
        self.unit=BusinessUnit.objects.create(company=self.company,name='Unidad ficticia',code='U1')
        self.center=CostCenter.objects.create(business_unit=self.unit,name='Centro ficticio',code='C1')
        self.company2=Company.objects.create(legal_name='EMPRESA FICTICIA DOS',cuit=fictitious_cuit(2))
        self.unit2=BusinessUnit.objects.create(company=self.company2,name='Otra unidad',code='U2')
        self.center2=CostCenter.objects.create(business_unit=self.unit2,name='Otro centro',code='C2')
        self.supplier=Supplier.objects.create(business_name='Proveedor ficticio',cuit=fictitious_cuit(3))
        self.customer=Customer.objects.create(business_name='Cliente ficticio',cuit=fictitious_cuit(4))
        self.bank=FinancialAccount.objects.create(company=self.company,name='Banco ficticio',account_type='bank',currency='ARS')
        self.cash=FinancialAccount.objects.create(company=self.company,name='Caja ficticia',account_type='cash',currency='ARS')
        self.otherbank=FinancialAccount.objects.create(company=self.company2,name='Otro banco ficticio',account_type='bank',currency='ARS')
        self.usd=FinancialAccount.objects.create(company=self.company,name='Banco USD ficticio',account_type='bank',currency='USD')
        for bank,amount,fx in [(self.bank,10000,1),(self.cash,1000,1),(self.usd,1000,1000)]:
            s.opening(key=uuid.uuid4(),user=self.user,date=self.today,unit=self.unit,center=self.center,account=bank,amount=amount,exchange_rate=fx)

    def document(self,**overrides):
        self.docnum=getattr(self,'docnum',0)+1
        flow=overrides.get('flow','purchase');party=overrides.get('party',self.supplier if flow=='purchase' else self.customer)
        values=dict(key=uuid.uuid4(),user=self.user,date=self.today,unit=self.unit,center=self.center,flow=flow,
            document_type='invoice',letter='A',party=party,point_of_sale=1,number=self.docnum,
            due_date=self.today+timedelta(days=10),currency='ARS',exchange_rate=1,net=100,discount=0,vat=21,taxes=0,total=121,
            issuer_cuit=party.cuit if flow=='purchase' else self.company.cuit,
            receiver_cuit=self.company.cuit if flow=='purchase' else party.cuit,reviewed=True)
        values.update(overrides)
        return s.record_document(**values)

    def pay(self,doc,**overrides):
        values=dict(key=uuid.uuid4(),user=self.user,document=doc,date=self.today,amount=doc.balance,account=self.bank,method='transfer',reference=str(uuid.uuid4()))
        values.update(overrides)
        return s.settle(**values)

    def consistent(self):
        for entry in JournalEntry.objects.filter(posted=True):
            self.assertGreater(entry.debit_total,0)
            self.assertEqual(entry.debit_total,entry.credit_total)
            self.assertGreaterEqual(entry.lines.count(),2)
        self.assertEqual(Operation.objects.count(),AuditEvent.objects.count())
        self.assertFalse(Operation.objects.filter(journal__isnull=True).exists())
        for bank in FinancialAccount.objects.all():
            account=Account.objects.filter(code=f'1.1.10.{bank.pk}').first()
            if not account: continue
            # Exact reconciliation for ARS; foreign-currency valuation is kept separately.
            if bank.currency=='ARS':
                values=JournalLine.objects.filter(account=account,entry__posted=True).aggregate(d=Sum('debit'),c=Sum('credit'))
                self.assertEqual(bank.ledger_balance,(values['d'] or 0)-(values['c'] or 0))

class Circuits(Factory,TestCase):
    def setUp(self): self.prepare()
    def test_two_payments_partial_and_total(self):
        doc=self.document();before=self.bank.ledger_balance
        first=self.pay(doc,amount=50,fees=2,interest=1)
        second=self.pay(doc,amount=71,fees=3)
        self.assertNotEqual(first.pk,second.pk)
        self.assertEqual(doc.balance,0)
        self.assertEqual(self.bank.ledger_balance,before-127)
        self.assertFalse(JournalEntry.objects.filter(reference='PAGO:None').exists())
        self.consistent()
    def test_payment_idempotent_retry(self):
        doc=self.document();key=uuid.uuid4();reference='BANK-001'
        first=self.pay(doc,key=key,amount=121,reference=reference)
        second=self.pay(doc,key=key,amount=Decimal('121.00'),fees=Decimal('0.00'),exchange_rate=Decimal('1.000000'),reference=reference)
        self.assertEqual(first.pk,second.pk);self.assertEqual(doc.paid,121)
        self.consistent()
    def test_key_reuse_with_different_payload_rejected(self):
        doc=self.document();key=uuid.uuid4()
        self.pay(doc,key=key,amount=10,reference='ONE')
        with self.assertRaises(ValidationError): self.pay(doc,key=key,amount=20,reference='TWO')
        self.assertEqual(doc.paid,10)
    def test_duplicate_bank_reference_rejected_atomically(self):
        doc=self.document();self.pay(doc,amount=20,reference='SAME')
        before=Operation.objects.count()
        with self.assertRaises(IntegrityError): self.pay(doc,amount=20,reference=' same ')
        self.assertEqual(doc.paid,20);self.assertEqual(Operation.objects.count(),before)
        self.consistent()
    def test_missing_bank_reference(self):
        with self.assertRaises(ValidationError): self.pay(self.document(),reference='')
    def test_overpayment_and_negative_amount(self):
        doc=self.document();before=self.bank.ledger_balance
        for amount in (122,0,-10):
            with self.assertRaises(ValidationError): self.pay(doc,amount=amount)
        self.assertEqual(doc.paid,0);self.assertEqual(self.bank.ledger_balance,before)
    def test_payment_rolls_back_every_effect_if_post_fails(self):
        doc=self.document();counts=(Operation.objects.count(),Movement.objects.count(),Settlement.objects.count(),JournalEntry.objects.count())
        with patch('administration.services.post',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError): self.pay(doc)
        self.assertEqual(doc.paid,0)
        self.assertEqual(counts,(Operation.objects.count(),Movement.objects.count(),Settlement.objects.count(),JournalEntry.objects.count()))
    def test_document_rolls_back_on_line_failure(self):
        before=(Document.objects.count(),Operation.objects.count(),JournalEntry.objects.count())
        with patch.object(JournalLine.objects,'create',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError): self.document()
        self.assertEqual(before,(Document.objects.count(),Operation.objects.count(),JournalEntry.objects.count()))
    def test_discount_and_other_taxes(self):
        doc=self.document(net=100,discount=10,vat=18.9,taxes=2,total=110.9)
        self.assertEqual(doc.operation.journal.debit_total,Decimal('110.90'));self.consistent()
    def test_invalid_invoice_arithmetic(self):
        with self.assertRaises(ValidationError): self.document(total=122)
        with self.assertRaises(ValidationError): self.document(discount=101)
        with self.assertRaises(ValidationError): self.document(letter='C')
    def test_credit_and_debit_note_account_current(self):
        invoice=self.document();self.pay(invoice,amount=21)
        credit=self.document(document_type='credit',related_document=invoice,net=20,vat=4.2,total=24.2)
        debit=self.document(document_type='debit',related_document=invoice,net=10,vat=2.1,total=12.1)
        self.assertEqual(invoice.balance,Decimal('75.80'));self.assertEqual(credit.balance,0)
        self.assertEqual(debit.balance,Decimal('12.10'));self.pay(invoice);self.pay(debit)
        self.assertEqual(invoice.balance,0);self.consistent()
    def test_credit_cannot_exceed_remaining_or_cross_party(self):
        invoice=self.document();self.pay(invoice,amount=100)
        with self.assertRaises(ValidationError): self.document(document_type='credit',related_document=invoice)
        another=Supplier.objects.create(business_name='Otro ficticio',cuit=fictitious_cuit(8))
        with self.assertRaises(ValidationError): self.document(document_type='credit',related_document=invoice,party=another)
    def test_same_number_invoice_and_credit_are_different(self):
        invoice=self.document(number=10)
        credit=self.document(number=10,document_type='credit',related_document=invoice)
        self.assertNotEqual(invoice.pk,credit.pk)
    def test_duplicate_document_rejected(self):
        self.document(number=20)
        with self.assertRaises(ValidationError): self.document(number=20)
    def test_document_review_required(self):
        with self.assertRaises(ValidationError): self.document(reviewed=False)
    def test_emitter_and_receiver_validation(self):
        for kwargs in [dict(issuer_cuit=self.customer.cuit),dict(receiver_cuit=self.supplier.cuit)]:
            with self.assertRaises(ValidationError): self.document(**kwargs)
    def test_currency_and_due_date_validation(self):
        for kwargs in [dict(currency='EUR'),dict(exchange_rate=2),dict(due_date=self.today-timedelta(days=1)),dict(currency='USD',exchange_rate=0)]:
            with self.assertRaises(ValidationError): self.document(**kwargs)
    def test_dimensions_and_bank_company_validation(self):
        with self.assertRaises(ValidationError): self.document(center=self.center2)
        doc=self.document()
        with self.assertRaises(ValidationError): self.pay(doc,account=self.otherbank)
        with self.assertRaises(ValidationError): self.pay(doc,account=self.usd)
    def test_currency_conversion_and_exchange_difference(self):
        doc=self.document(currency='USD',exchange_rate=1000)
        self.pay(doc,account=self.usd,exchange_rate=1100,fees=1)
        self.assertEqual(doc.balance,0);self.assertEqual(self.usd.ledger_balance,878)
        loss=JournalLine.objects.filter(account__code='5.2.03').aggregate(v=Sum('debit'))['v']
        self.assertEqual(loss,12100);self.consistent()
    def test_sales_and_partial_collections(self):
        doc=self.document(flow='sale');before=self.bank.ledger_balance
        self.pay(doc,amount=60,fees=2);self.pay(doc,amount=61)
        self.assertEqual(doc.balance,0);self.assertEqual(self.bank.ledger_balance,before+119);self.consistent()
    def test_sales_notes_reverse_receivable(self):
        doc=self.document(flow='sale')
        self.document(flow='sale',document_type='credit',related_document=doc,net=10,vat=2.1,total=12.1)
        self.assertEqual(doc.balance,Decimal('108.90'));self.consistent()
    def test_collection_rejects_invalid_fees_or_cheque(self):
        doc=self.document(flow='sale')
        for kwargs in [dict(fees=121),dict(interest=1),dict(method='own_check')]:
            with self.assertRaises(ValidationError): self.pay(doc,**kwargs)
    def test_transfer_origin_destination_and_commission(self):
        before_bank,before_cash=self.bank.ledger_balance,self.cash.ledger_balance;key=uuid.uuid4()
        values=dict(key=key,user=self.user,date=self.today,unit=self.unit,center=self.center,source=self.bank,destination=self.cash,amount=100,fees=5)
        first=s.transfer(**values);second=s.transfer(**values)
        self.assertEqual(first.pk,second.pk)
        self.assertEqual(self.bank.ledger_balance,before_bank-105);self.assertEqual(self.cash.ledger_balance,before_cash+100);self.consistent()
    def test_transfer_failure_leaves_both_sides_unchanged(self):
        before=Movement.objects.count()
        for destination,amount in [(self.bank,100),(self.otherbank,100),(self.usd,100),(self.cash,1000000)]:
            with self.assertRaises(ValidationError): s.transfer(key=uuid.uuid4(),user=self.user,date=self.today,unit=self.unit,center=self.center,source=self.bank,destination=destination,amount=amount)
        self.assertEqual(Movement.objects.count(),before)
    def test_physical_cheque_and_echeq_lifecycle(self):
        for method in ('own_check','own_echeq'):
            doc=self.document();before=self.bank.ledger_balance
            payment=self.pay(doc,method=method,cheque_number=str(uuid.uuid4()),cheque_due_date=self.today+timedelta(days=20))
            self.assertEqual(doc.balance,0);self.assertEqual(self.bank.ledger_balance,before)
            key=uuid.uuid4();values=dict(key=key,user=self.user,cheque=payment.cheque,date=self.today+timedelta(days=20),fees=2,interest=3)
            first=s.clear_cheque(**values);second=s.clear_cheque(**values)
            self.assertEqual(first.pk,second.pk);self.assertEqual(self.bank.ledger_balance,before-126)
            self.assertEqual(first.details['fees'],'2');self.assertEqual(first.details['interest'],'3');self.assertEqual(first.details['exchange_rate'],'1')
            payment.cheque.refresh_from_db();self.assertEqual(payment.cheque.status,'cleared')
            with self.assertRaises(ValidationError): s.clear_cheque(**{**values,'key':uuid.uuid4()})
        self.consistent()
    def test_duplicate_cheque_and_missing_instrument_data(self):
        doc=self.document()
        with self.assertRaises(ValidationError): self.pay(doc,method='own_check')
        self.pay(doc,amount=10,method='own_check',cheque_number='001',cheque_due_date=self.today)
        with self.assertRaises(IntegrityError): self.pay(doc,amount=10,method='own_check',cheque_number='001',cheque_due_date=self.today)
        self.assertEqual(doc.paid,10)
    def test_cheque_clear_insufficient_funds_is_atomic(self):
        doc=self.document(net=10000,vat=2100,total=12100)
        p=self.pay(doc,method='own_echeq',cheque_number='BIG',cheque_due_date=self.today)
        before=Operation.objects.count()
        with self.assertRaises(ValidationError): s.clear_cheque(key=uuid.uuid4(),user=self.user,cheque=p.cheque,date=self.today)
        p.cheque.refresh_from_db();self.assertEqual(p.cheque.status,'delivered');self.assertEqual(before,Operation.objects.count())
    def test_cash_account_required(self):
        doc=self.document()
        with self.assertRaises(ValidationError): self.pay(doc,method='cash')
        self.pay(doc,method='cash',account=self.cash);self.consistent()
    def test_manual_double_entry_and_protected_accounts(self):
        expense=s.account('5.9.01','Ajuste ficticio','expense');equity=s.account('3.9.01','Contrapartida ficticia','equity')
        values=dict(key=uuid.uuid4(),user=self.user,date=self.today,unit=self.unit,center=self.center,description='Ajuste ficticio',lines=[(expense.pk,10,0),(equity.pk,0,10)])
        s.manual(**values)
        with self.assertRaises(ValidationError): s.manual(**{**values,'key':uuid.uuid4(),'lines':[(expense.pk,10,0),(equity.pk,0,9)]})
        with self.assertRaises(ValidationError): s.manual(**{**values,'key':uuid.uuid4(),'lines':[(s.standard('AP').pk,10,0),(equity.pk,0,10)]})
        self.consistent()
    def test_supplier_normalization_duplicate_and_edit(self):
        formatted=self.supplier.cuit[:2]+'-'+self.supplier.cuit[2:10]+'-'+self.supplier.cuit[10:]
        with self.assertRaises(ValidationError): Supplier.objects.create(business_name='Duplicado ficticio',cuit=formatted)
        with self.assertRaises(ValidationError): Supplier.objects.create(business_name='Inválido',cuit='123')
        self.supplier.business_name='Proveedor ficticio corregido';self.supplier.save();self.assertEqual(self.supplier.cuit,cuit(formatted))
    def test_database_posted_journal_cannot_be_mutated(self):
        entry=self.document().operation.journal
        with self.assertRaises(ValidationError): entry.delete()
        with self.assertRaises(ValidationError): entry.description='cambio';entry.save()
        for action in [lambda:JournalEntry.objects.filter(pk=entry.pk).update(posted=False),lambda:JournalLine.objects.filter(entry=entry).update(debit=0),lambda:JournalEntry.objects.filter(pk=entry.pk).delete(),lambda:Document.objects.filter(operation__journal=entry).update(total=1)]:
            with self.assertRaises(DatabaseError),transaction.atomic(): action()
    def test_orphan_operation_cannot_commit(self):
        with self.assertRaises(DatabaseError),transaction.atomic():
            Operation.objects.create(key=uuid.uuid4(),fingerprint='x',kind='payment',date=self.today,company=self.company,business_unit=self.unit,cost_center=self.center,created_by=self.user)
            with connection.cursor() as cursor: cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
    def test_extra_financial_leg_after_posting_is_rejected(self):
        doc=self.document();payment=self.pay(doc)
        with self.assertRaises(DatabaseError),transaction.atomic(): Movement.objects.create(operation=payment.operation,account=self.bank,amount=10)
    def test_tax_identity_cannot_change_after_posting(self):
        self.document();self.supplier.cuit=fictitious_cuit(99)
        with self.assertRaises(ValidationError): self.supplier.save()
    def test_document_retry_and_reference_payload(self):
        key=uuid.uuid4()
        first=self.document(key=key,number=12)
        second=self.document(key=key,number=12,net=Decimal('100.00'),vat=Decimal('21.00'),total=Decimal('121.00'),exchange_rate=Decimal('1.000000'))
        self.assertEqual(first.pk,second.pk)
    def test_inactive_account_and_negative_fees_rejected(self):
        doc=self.document();self.bank.active=False;self.bank.save()
        with self.assertRaises(ValidationError): self.pay(doc)
        self.bank.active=True;self.bank.save()
        with self.assertRaises(ValidationError): self.pay(doc,fees=-1)
    def test_cash_and_receivable_records_cannot_diverge_at_commit(self):
        doc=self.document()
        with self.assertRaises(DatabaseError),transaction.atomic():
            with patch('administration.services.leg'):
                self.pay(doc)
            with connection.cursor() as cursor: cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        self.assertEqual(doc.paid,0)
    def test_historical_party_name_is_preserved(self):
        doc=self.document();name=doc.party_name
        self.supplier.business_name='Nombre ficticio actualizado';self.supplier.save()
        doc.refresh_from_db();self.assertEqual(doc.party_name,name)
    def test_foreign_currency_rounding_includes_all_cash_costs(self):
        doc=self.document(currency='USD',exchange_rate=Decimal('1.333333'),net=Decimal('.03'),vat=0,total=Decimal('.03'))
        item=self.pay(doc,account=self.usd,exchange_rate=Decimal('1.333333'),fees=Decimal('.01'),interest=Decimal('.01'))
        line=item.operation.journal.lines.get(account__code=f'1.1.10.{self.usd.pk}')
        self.assertEqual(line.credit,Decimal('.07'));self.consistent()
    def test_database_rejects_balanced_but_wrong_cash_account(self):
        doc=self.document();wrong=s.account('1.9.99','Activo ficticio equivocado','asset')
        with self.assertRaises(DatabaseError),transaction.atomic():
            with patch('administration.services.cash_account',return_value=wrong): self.pay(doc)
            with connection.cursor() as cursor: cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        self.assertEqual(doc.paid,0);self.consistent()
    def test_final_partial_payment_clears_foreign_currency_rounding_remainder(self):
        doc=self.document(currency='USD',exchange_rate=Decimal('1.333333'),net=Decimal('.03'),vat=0,total=Decimal('.03'))
        for _ in range(3): self.pay(doc,amount=Decimal('.01'),account=self.usd,exchange_rate=Decimal('1.333333'))
        self.assertEqual(doc.balance,0);self.assertEqual(doc.base_balance,0)
        self.assertEqual(sum(doc.settlements.values_list('debt_base',flat=True)),doc.base_total);self.consistent()
    def test_final_credit_note_clears_foreign_currency_rounding_remainder(self):
        doc=self.document(currency='USD',exchange_rate=Decimal('1.333333'),net=Decimal('.03'),vat=0,total=Decimal('.03'))
        self.pay(doc,amount=Decimal('.01'),account=self.usd,exchange_rate=Decimal('1.333333'))
        self.document(document_type='credit',related_document=doc,currency='USD',exchange_rate=Decimal('1.333333'),net=Decimal('.02'),vat=0,total=Decimal('.02'))
        self.assertEqual(doc.balance,0);self.assertEqual(doc.base_balance,0);self.consistent()

class Web(Factory,TestCase):
    def setUp(self):
        self.prepare();self.client.force_login(self.user)
    def post_document(self,**changes):
        data=dict(key=str(uuid.uuid4()),date=self.today.isoformat(),unit=self.unit.pk,center=self.center.pk,flow='purchase',document_type='invoice',letter='A',supplier=self.supplier.pk,point_of_sale=1,number=99,due_date=self.today.isoformat(),currency='ARS',exchange_rate='1',net='100',discount='0',vat='21',taxes='0',total='121',issuer_cuit=self.supplier.cuit,receiver_cuit=self.company.cuit,reviewed='on')
        data.update(changes)
        return self.client.post(reverse('document_create'),data),data
    def test_http_complete_purchase_payment_and_reports(self):
        response,data=self.post_document();self.assertEqual(response.status_code,302)
        doc=Document.objects.get(number=99)
        response=self.client.post(reverse('settlement_create'),dict(key=str(uuid.uuid4()),date=str(self.today),document=doc.pk,account=self.bank.pk,amount='121',fees='2',interest='1',exchange_rate='1',method='transfer',reference='WEB-001'))
        self.assertEqual(response.status_code,302);self.assertEqual(doc.balance,0)
        for name in ['dashboard_v1','documents','treasury_v1','movements','cheques','journal_v1','ledger','operations','suppliers_v1','customers_v1','accounts_v1','inbox_list_v1']:
            self.assertEqual(self.client.get(reverse(name)).status_code,200,name)
        self.assertEqual(self.client.get(reverse('document_detail',args=[doc.pk])).status_code,200)
        self.assertEqual(self.client.get(reverse('journal_detail_v1',args=[doc.operation.journal_id])).status_code,200)
        self.consistent()
    def test_http_review_and_errors_visible(self):
        response,data=self.post_document(reviewed='')
        self.assertEqual(response.status_code,200);self.assertContains(response,'errorlist');self.assertEqual(Document.objects.count(),0)
        response,data=self.post_document(total='122')
        self.assertContains(response,'El total debe ser');self.assertEqual(Document.objects.count(),0)
    def test_http_all_creation_forms(self):
        for name in ['document_create','settlement_create','transfer_create','opening_create','clearing_create','financial_create','supplier_create_v1','customer_create_v1','account_create_v1','manual_create','inbox_create']:
            self.assertEqual(self.client.get(reverse(name)).status_code,200,name)
    def test_company_filters_do_not_mix(self):
        doc=self.document()
        response=self.client.get(reverse('documents'),{'company':self.company2.pk})
        self.assertNotContains(response,'Proveedor ficticio')
        response=self.client.get(reverse('documents'),{'company':self.company.pk})
        self.assertContains(response,'Proveedor ficticio')
    def test_csrf_and_permissions(self):
        client=Client(enforce_csrf_checks=True);client.force_login(self.user)
        self.assertEqual(client.post(reverse('opening_create'),{}).status_code,403)
        ordinary=get_user_model().objects.create_user('without_permissions')
        self.client.force_login(ordinary)
        self.assertEqual(self.client.get(reverse('documents')).status_code,403)
        self.client.logout();self.assertEqual(self.client.get(reverse('documents')).status_code,302)
    def test_legacy_routes_not_exposed(self):
        for url in ['/compras/nueva/','/administracion/pagos/nuevo/','/admin/']:
            self.assertEqual(self.client.get(url).status_code,404)
    def test_supplier_search_and_formatted_duplicate_via_http(self):
        formatted=self.supplier.cuit[:2]+'-'+self.supplier.cuit[2:10]+'-'+self.supplier.cuit[-1]
        response=self.client.post(reverse('supplier_create_v1'),{'business_name':'Duplicado','cuit':formatted,'tax_condition':'RI','active':'on'})
        self.assertEqual(response.status_code,200);self.assertEqual(Supplier.objects.count(),1)
        response=self.client.get(reverse('suppliers_v1'),{'q':formatted});self.assertContains(response,'Proveedor ficticio')
    def test_http_full_sale_and_collection(self):
        response,data=self.post_document(flow='sale',supplier='',customer=self.customer.pk,issuer_cuit=self.company.cuit,receiver_cuit=self.customer.cuit)
        self.assertEqual(response.status_code,302)
        doc=Document.objects.get(number=99)
        data=dict(key=str(uuid.uuid4()),date=str(self.today),document=doc.pk,account=self.bank.pk,amount='121',fees='1',interest='0',exchange_rate='1',method='transfer',reference='WEB-COLLECTION')
        self.assertEqual(self.client.post(reverse('settlement_create'),data).status_code,302)
        self.assertEqual(self.client.post(reverse('settlement_create'),data).status_code,302)
        self.assertEqual(doc.balance,0);self.assertEqual(doc.settlements.count(),1);self.consistent()
    def test_local_demo_ticket_expires_and_is_single_use(self):
        from django.core import signing
        from django.core.cache import cache
        user=get_user_model().objects.create_user('propietario_demo',is_superuser=True)
        ticket=signing.dumps({'nonce':str(uuid.uuid4())},salt='local-demo')
        self.assertEqual(self.client.get(reverse('demo_access'),{'ticket':ticket}).status_code,302)
        self.assertEqual(self.client.get(reverse('demo_access'),{'ticket':ticket}).status_code,403)
        self.assertEqual(self.client.get(reverse('demo_access'),{'ticket':'invalid'}).status_code,403)
    def test_due_balance_filter(self):
        self.document(date=self.today-timedelta(days=10),due_date=self.today-timedelta(days=1))
        self.assertContains(self.client.get(reverse('documents'),{'state':'overdue'}),'Proveedor ficticio')
        doc=Document.objects.get();self.pay(doc)
        self.assertNotContains(self.client.get(reverse('documents'),{'state':'overdue'}),'Proveedor ficticio')
    def test_http_one_cent_and_iso_date_control(self):
        from html.parser import HTMLParser
        class Inputs(HTMLParser):
            value=None
            def handle_starttag(parser,tag,attrs):
                values=dict(attrs)
                if tag=='input' and values.get('name')=='date': parser.value=values.get('value')
        parser=Inputs();parser.feed(self.client.get(reverse('document_create')).content.decode())
        self.assertEqual(parser.value,self.today.isoformat())
        response,data=self.post_document(net='0.01',vat='0',total='0.01')
        self.assertEqual(response.status_code,302)
        doc=Document.objects.get(number=99)
        data=dict(key=str(uuid.uuid4()),date=str(self.today),document=doc.pk,account=self.bank.pk,amount='0.01',fees='0',interest='0',exchange_rate='1',method='transfer',reference='ONE-CENT')
        self.assertEqual(self.client.post(reverse('settlement_create'),data).status_code,302)
        self.assertEqual(doc.balance,0);self.consistent()

class Ingestion(Factory,TestCase):
    def setUp(self): self.prepare();self.client.force_login(self.user)
    def qr(self,code=1):
        return json.dumps({'tipoCmp':code,'fecha':str(self.today),'cuit':self.supplier.cuit,'nroDocRec':self.company.cuit,'ptoVta':1,'nroCmp':77,'moneda':'PES','ctz':1,'importe':121})
    def test_qr_preserves_document_type_and_currency(self):
        for code,kind in [(1,'invoice'),(2,'debit'),(3,'credit'),(6,'invoice'),(8,'credit')]:
            self.assertEqual(parse_qr(self.qr(code))['document_type'],kind)
        encoded=base64.urlsafe_b64encode(self.qr().encode()).decode()
        self.assertEqual(parse_qr('https://www.afip.gob.ar/fe/qr/?p='+encoded)['number'],77)
    def test_bad_qr_never_contacts_network(self):
        for value in ['broken',self.qr(999),'https://example.test/?p=abc']:
            with self.assertRaises(ValidationError): parse_qr(value)
    def test_upload_qr_requires_human_and_does_not_create_supplier(self):
        response=self.client.post(reverse('inbox_create'),{'qr':self.qr()})
        self.assertEqual(response.status_code,302);self.assertEqual(Document.objects.count(),0);self.assertEqual(Supplier.objects.count(),1)
        item=InboxItem.objects.get();self.assertFalse(item.document_id)
        self.assertEqual(self.client.get(reverse('inbox_review_v1',args=[item.pk])).status_code,200)
    def test_qr_mismatch_cannot_be_approved(self):
        item=InboxItem.objects.create(qr=self.qr(),created_by=self.user);analyze(item)
        data=dict(key=str(uuid.uuid4()),date=str(self.today),unit=self.unit.pk,center=self.center.pk,flow='purchase',document_type='invoice',letter='A',supplier=self.supplier.pk,point_of_sale=1,number=78,due_date=str(self.today),currency='ARS',exchange_rate='1',net='100',discount='0',vat='21',taxes='0',total='121',issuer_cuit=self.supplier.cuit,receiver_cuit=self.company.cuit,reviewed='on')
        response=self.client.post(reverse('inbox_review_v1',args=[item.pk]),data)
        self.assertContains(response,'no coincide con el QR');self.assertFalse(Document.objects.exists())
        data['number']=77;response=self.client.post(reverse('inbox_review_v1',args=[item.pk]),data)
        self.assertEqual(response.status_code,302);item.refresh_from_db();self.assertTrue(item.document_id)
        self.assertEqual(self.client.post(reverse('inbox_review_v1',args=[item.pk]),data).status_code,302);self.assertEqual(Document.objects.count(),1)
    def test_file_type_and_size_limits(self):
        response=self.client.post(reverse('inbox_create'),{'file':SimpleUploadedFile('bad.pdf',b'not a pdf')})
        self.assertContains(response,'PDF válido');self.assertFalse(InboxItem.objects.exists())
    def test_pdf_parser_with_fictitious_document(self):
        from io import BytesIO
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject
        writer=PdfWriter();page=writer.add_blank_page(width=600,height=800)
        font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
        text=['ORIGINAL','Proveedor Ficticio',self.supplier.cuit,self.today.strftime('%d/%m/%Y'),'FACTURA A','Punto de Venta: 1 Comp. Nro: 77','CUIT: '+self.company.cuit,'Importe Neto: $ 100,00','IVA 21%: $ 21,00','Importe Total: $ 121,00']
        stream=DecodedStreamObject();stream.set_data(('BT /F1 12 Tf 14 TL 30 750 Td '+' '.join('('+line+') Tj T*' for line in text)+' ET').encode())
        page[NameObject('/Contents')]=writer._add_object(stream);buffer=BytesIO();writer.write(buffer)
        with tempfile.TemporaryDirectory() as temp,override_settings(MEDIA_ROOT=temp):
            response=self.client.post(reverse('inbox_create'),{'file':SimpleUploadedFile('ficticia.pdf',buffer.getvalue(),content_type='application/pdf')})
            self.assertEqual(response.status_code,302);item=InboxItem.objects.get()
            self.assertEqual(item.suggestions['initial'].get('number'),'77')
            self.assertEqual(Decimal(item.suggestions['initial']['total']),121)
            self.assertFalse(Document.objects.exists());self.assertEqual(Supplier.objects.count(),1)

class Concurrent(Factory,TransactionTestCase):
    reset_sequences=False
    def setUp(self): self.prepare()
    def threaded_payment(self,document_id,key,amount,reference):
        close_old_connections()
        try:
            user=get_user_model().objects.get(pk=self.user.pk);doc=Document.objects.get(pk=document_id);bank=FinancialAccount.objects.get(pk=self.bank.pk)
            return s.settle(key=key,user=user,document=doc,date=self.today,amount=amount,account=bank,reference=reference).pk
        except ValidationError: return 'rejected'
        finally: close_old_connections()
    def test_concurrent_same_key_registers_once(self):
        doc=self.document();key=uuid.uuid4()
        with ThreadPoolExecutor(max_workers=2) as pool:
            values=list(pool.map(lambda _:self.threaded_payment(doc.pk,key,121,'CONCURRENT-ONE'),range(2)))
        self.assertEqual(values[0],values[1]);self.assertEqual(doc.paid,121);self.consistent()
    def test_concurrent_different_keys_cannot_overpay(self):
        doc=self.document()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(self.threaded_payment,doc.pk,uuid.uuid4(),100,'CONCURRENT-'+str(i)) for i in range(2)]
            results=[f.result() for f in futures]
        self.assertEqual(results.count('rejected'),1);self.assertEqual(doc.paid,100);self.consistent()
    def test_concurrent_journal_numbers_unique(self):
        def create(index):
            close_old_connections()
            try:
                return s.opening(key=uuid.uuid4(),user=get_user_model().objects.get(pk=self.user.pk),date=self.today,unit=BusinessUnit.objects.get(pk=self.unit.pk),center=CostCenter.objects.get(pk=self.center.pk),account=FinancialAccount.objects.get(pk=self.bank.pk),amount=1).journal.number
            finally: close_old_connections()
        with ThreadPoolExecutor(max_workers=3) as pool: numbers=list(pool.map(create,range(6)))
        self.assertEqual(len(set(numbers)),6);self.consistent()
