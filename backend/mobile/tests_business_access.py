import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from administration.models import Document, InboxItem, Settlement
from administration.tests import fictitious_cuit
from administration.tests_receipts import payload
from closing.models import Event, Period, Statement
from closing.tests import Fixture
from suppliers.models import Supplier
from .business_access import (
    ACCOUNTANT_GROUP, business_menu, configure_accountant_demo, sync_after_migrate,
)
from .roles import configure_roles


class AccountantAccessTests(Fixture, TestCase):
    def setUp(self):
        self.setup_closing()
        self.period.delete()  # Each test starts with no fictitious month configured.
        self.user = configure_accountant_demo()
        self.client.force_login(self.user)
        self.mobile = Client(HTTP_USER_AGENT='Mozilla/5.0 (iPhone; CPU iPhone OS) Mobile Safari')
        self.mobile.force_login(self.user)

    def post(self, client, route, data, *args):
        response = client.post(reverse(route, args=args), data)
        errors = response.context['form'].errors.as_json() if response.context and 'form' in response.context else ''
        self.assertEqual(response.status_code, 302, (route, errors))
        return response

    def invoice(self, **extra):
        data = dict(key=str(uuid.uuid4()), flow='purchase', date=str(self.today),
                    due_date=str(self.today), unit=self.unit.pk, center=self.center.pk,
                    document_type='invoice', letter='A', supplier=self.supplier.pk,
                    point_of_sale=1, number=77, issuer_cuit=self.supplier.cuit,
                    receiver_cuit=self.company.cuit, currency='ARS', exchange_rate='1',
                    net='100', discount='0', vat='21', taxes='0', total='121', reviewed='on')
        return {**data, **extra}

    def test_desktop_and_mobile_business_circuit(self):
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        company_contact = dict(business_name='Proveedor de prueba contadora', trade_name='Marca ficticia',
                               cuit=fictitious_cuit(121), tax_condition='RI', active='on')
        self.post(self.client, 'supplier_create_v1', company_contact)
        supplier = Supplier.objects.get(cuit=company_contact['cuit'])
        self.post(self.mobile, 'supplier_edit_v1', {**company_contact, 'trade_name': 'Marca editada'}, supplier.pk)
        self.assertContains(self.mobile.get(reverse('suppliers_v1'), {'q': 'Marca editada'}), supplier.business_name)

        new_cuit = fictitious_cuit(122)
        self.post(self.mobile, 'receive_v13', {
            'receipt_key': str(uuid.uuid4()), 'origin': 'mobile',
            'qr': payload(cuit=new_cuit, nroDocRec=self.company.cuit, fecha=str(self.today), importe=125),
        })
        inbox = InboxItem.objects.get()
        self.post(self.mobile, 'inbox_review_v1', {
            **self.invoice(total='121', supplier='', issuer_cuit=new_cuit),
            'receipt_action': 'create_supplier', 'new_supplier-cuit': new_cuit,
            'new_supplier-business_name': 'Proveedor desde factura', 'new_supplier-tax_condition': 'RI',
        }, inbox.pk)
        inbox.refresh_from_db()
        self.assertEqual(inbox.draft['values']['total'], '121')
        self.assertFalse(inbox.document_id)
        linked = Supplier.objects.get(cuit=new_cuit)
        self.assertEqual(inbox.draft['values']['supplier'], str(linked.pk))
        self.post(self.mobile, 'inbox_review_v1', {
            **self.invoice(key=inbox.draft['values']['key'], supplier=linked.pk, issuer_cuit=new_cuit),
            'draft_revision': str(inbox.draft['revision']),
            'correction_reason': 'Importe cotejado contra factura ficticia',
        }, inbox.pk)
        inbox.refresh_from_db()
        purchase = inbox.document
        self.assertEqual(purchase.operation.created_by, self.user)
        self.assertEqual(inbox.revisions.get(action='confirmed').actor, self.user)

        self.post(self.client, 'document_create', self.invoice(
            flow='sale', supplier='', customer=self.customer.pk, issuer_cuit=self.company.cuit,
            receiver_cuit=self.customer.cuit,
        ))
        sale = Document.objects.get(flow='sale')
        for doc, reference in ((purchase, 'PAGO-DEMO'), (sale, 'COBRO-DEMO')):
            self.post(self.mobile, 'settlement_create', {
                'key': str(uuid.uuid4()), 'date': str(self.today), 'document': doc.pk,
                'account': self.bank.pk, 'amount': '100', 'fees': '0', 'interest': '0',
                'exchange_rate': '1', 'method': 'transfer', 'reference': reference,
            })
        self.assertEqual(Settlement.objects.filter(operation__created_by=self.user).count(), 2)

        self.post(self.client, 'tax_start', {'company': self.company.pk,
                  'month': str(self.today.replace(day=1)), 'technical_opening': '0', 'freely_available_opening': '0'})
        self.period = Period.objects.get(company=self.company)
        for doc in (purchase, sale):
            self.post(self.mobile, 'tax_fiscal', {
                'exempt': '0', 'untaxed': '0', 'computable': '21' if doc == purchase else '0',
                'source': 'Cotejo ficticio', 'vat-TOTAL_FORMS': '1', 'vat-INITIAL_FORMS': '0',
                'vat-0-rate': '21', 'vat-0-net': '100', 'vat-0-vat': '21',
                **dict.fromkeys(('vat_perception', 'national', 'gross_income', 'municipal', 'internal', 'other'), '0'),
            }, self.period.pk, doc.pk)
        for flow in ('purchase', 'sale'):
            self.post(self.client, 'tax_official', {
                'flow': flow, 'separator': ',', 'file': SimpleUploadedFile('arca-ficticio.csv', self.official_data(flow)),
            }, self.period.pk)
        from closing.services import candidates
        for account in (self.bank, self.usd):
            args = self.bank_data(account)
            self.post(self.mobile, 'bank_import', {
                'account': account.pk, 'format': self.format.pk, 'start': str(args['start']),
                'end': str(args['end']), 'opening': str(args['opening']), 'closing': str(args['closing']),
                'file': SimpleUploadedFile('extracto-ficticio.csv', args['data']),
            })
            statement = Statement.objects.get(account=account)
            self.post(self.mobile, 'bank_action', {'action': 'auto'}, statement.pk)
            for line in statement.lines.filter(match__isnull=True):
                self.post(self.mobile, 'bank_action', {
                    'action': 'match', 'line': line.pk, 'movement': candidates(line)[0].pk,
                }, statement.pk)
            self.post(self.mobile, 'bank_action', {'action': 'close'}, statement.pk)
            statement.refresh_from_db()
            self.assertEqual(statement.closed_by, self.user)
        for state in ('review', 'approved', 'closed'):
            self.post(self.client, 'tax_status', {'state': state}, self.period.pk)
        self.period.refresh_from_db()
        self.assertEqual(self.period.state, 'closed')
        self.assertTrue(Event.objects.filter(actor=self.user, action='period_closed').exists())
        reports = ('dashboard_v1', 'inbox_list_v1', 'documents', 'settlements_v11',
                   'treasury_v1', 'movements', 'cheques', 'suppliers_v1', 'customers_v1',
                   'accountant', 'journal_v1', 'ledger', 'accounts_v1', 'operations')
        for client in (self.client, self.mobile):
            for route in reports:
                with self.subTest(route=route):
                    self.assertEqual(client.get(reverse(route)).status_code, 200)
            self.assertEqual(client.get(reverse('tax_download', args=[self.period.pk, 'xlsx'])).status_code, 200)
            self.assertEqual(client.get(reverse('tax_download', args=[self.period.pk, 'pdf'])).status_code, 200)
        self.assertContains(self.mobile.get(reverse('accountant')), 'Ver todos los módulos')
        self.assertContains(self.mobile.get(reverse('accountant')), reverse('supplier_create_v1').replace('nuevo/', ''))
        locked = self.mobile.post(reverse('document_create'), self.invoice(number=999))
        self.assertContains(locked, 'El período contable está cerrado')
        self.post(self.mobile, 'tax_status', {'state': 'open', 'reason': ''}, self.period.pk)
        self.period.refresh_from_db()
        self.assertEqual(self.period.state, 'closed')
        from accounting.models import JournalEntry
        with self.assertRaises(DatabaseError), transaction.atomic():
            JournalEntry.objects.filter(pk=purchase.operation.journal_id).update(posted=False)

    def test_no_technical_permissions_and_no_access_leak_to_other_profiles(self):
        configure_roles()
        others = get_user_model().objects.exclude(pk=self.user.pk)
        before = {u.pk: u.get_all_permissions() for u in others}
        configure_accountant_demo()
        self.assertEqual({u.pk: u.get_all_permissions() for u in others.all()}, before)
        permissions = self.user.get_all_permissions()
        self.assertTrue(permissions)
        self.assertFalse(any(p.startswith(('auth.', 'admin.', 'sessions.', 'contenttypes.'))
                             or '.delete_' in p for p in permissions))
        self.assertNotIn('accounting.change_journalentry', permissions)
        self.assertNotIn('closing.change_period', permissions)
        self.assertNotIn('mobile.view_securityevent', permissions)
        self.assertEqual(list(self.user.groups.values_list('name', flat=True)), [ACCOUNTANT_GROUP])
        for name in ('recepcion_demo', 'revision_demo', 'tesoreria_demo', 'consulta_demo'):
            self.mobile.force_login(others.get(username=name))
            self.assertEqual(self.mobile.post(reverse('supplier_create_v1'), {}).status_code, 403)
            self.assertEqual(self.mobile.post(reverse('document_create'), self.invoice()).status_code, 403)
            self.assertEqual(self.mobile.post(reverse('tax_start'), {}).status_code, 403)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post(reverse('supplier_create_v1'), {}).status_code, 403)

    def test_future_module_grants_only_declared_functional_permissions(self):
        module = SimpleNamespace(
            label='stock_example', models_module=object(),
            erp_business_permissions=('view_item', 'approve_transfer', 'delete_item', 'change_password'),
            erp_business_menu=(('Gestión', 'Stock', 'stock_example:items', 'view_item'),),
        )
        ct = ContentType.objects.create(app_label=module.label, model='item')
        for code in (*module.erp_business_permissions, 'change_item'):
            Permission.objects.create(content_type=ct, codename=code, name=code)
        installed = [*apps.get_app_configs(), module]
        with patch('mobile.business_access.apps.get_app_configs', return_value=installed):
            sync_after_migrate(module, 'default')
            self.assertIn(('Gestión', 'Stock', 'stock_example:items', 'stock_example.view_item'), list(business_menu()))
        user = get_user_model().objects.get(pk=self.user.pk)
        self.assertEqual({p for p in user.get_all_permissions() if p.startswith('stock_example.')},
                         {'stock_example.view_item', 'stock_example.approve_transfer'})
