from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from administration.models import InboxItem
from administration.tests import Factory, fictitious_cuit
from mobile.business_access import configure_accountant_demo
from mobile.roles import configure_roles
from suppliers.models import Supplier


class SupplierDirectoryTests(Factory, TestCase):
    def setUp(self):
        self.prepare()
        self.accountant = configure_accountant_demo()
        configure_roles()
        self.client.force_login(self.accountant)

    def data(self):
        return dict(cuit=fictitious_cuit(130), business_name='Proveedor de evaluación',
                    trade_name='Marca ficticia', tax_condition='RI', address='Domicilio ficticio',
                    phone='0000', email='qa@example.test', notes='Observación inicial', active='on')

    def test_accountant_creates_edits_searches_and_selects_supplier_with_history(self):
        directory = reverse('suppliers_v1')
        self.assertContains(self.client.get(directory), '+ Nuevo proveedor')
        response = self.client.post(reverse('supplier_create_v1'), self.data())
        supplier = Supplier.objects.get(cuit=self.data()['cuit'])
        self.assertRedirects(response, reverse('supplier_detail_v1', args=[supplier.pk]))
        response = self.client.post(reverse('supplier_edit_v1', args=[supplier.pk]),
                                    {**self.data(), 'notes': 'Observación editada'})
        self.assertRedirects(response, reverse('supplier_detail_v1', args=[supplier.pk]))
        change = supplier.changes.first()
        self.assertEqual(change.actor, self.accountant)
        self.assertEqual(change.before['notes'], 'Observación inicial')
        self.assertEqual(change.after['notes'], 'Observación editada')
        self.assertEqual(supplier.changes.count(), 2)
        self.assertContains(self.client.get(directory, {'q': 'Marca ficticia'}), supplier.business_name)
        self.assertContains(self.client.get(reverse('document_create')), supplier.business_name)
        duplicate = self.client.post(reverse('supplier_create_v1'), self.data())
        self.assertContains(duplicate, 'Ya existe un proveedor con ese CUIT')
        self.assertEqual(Supplier.objects.filter(cuit=supplier.cuit).count(), 1)

    def test_consultation_sees_read_only_detail_and_cannot_forge_writes(self):
        self.client.force_login(get_user_model().objects.get(username='consulta_demo'))
        page = self.client.get(reverse('suppliers_v1'))
        self.assertContains(page, 'Solo lectura')
        self.assertNotContains(page, '+ Nuevo proveedor')
        detail = reverse('supplier_detail_v1', args=[self.supplier.pk])
        self.assertContains(page, detail)
        self.assertNotContains(self.client.get(detail), 'Editar proveedor')
        for route, args in [('supplier_create_v1', []), ('supplier_edit_v1', [self.supplier.pk]),
                            ('supplier_detail_v1', [self.supplier.pk])]:
            self.assertEqual(self.client.post(reverse(route, args=args), self.data()).status_code, 403)
        self.assertFalse(Supplier.objects.filter(cuit=self.data()['cuit']).exists())

    def test_invoice_supplier_creation_records_history_and_keeps_the_draft(self):
        supplier_data = {f'new_supplier-{key}': value for key, value in self.data().items()}
        response = self.client.post(reverse('document_create'), {
            **supplier_data, 'flow': 'purchase', 'number': '147', 'total': '121',
            'receipt_action': 'create_supplier',
        })
        self.assertEqual(response.status_code, 302)
        supplier = Supplier.objects.get(cuit=self.data()['cuit'])
        draft = InboxItem.objects.get()
        self.assertEqual(draft.draft['values']['supplier'], str(supplier.pk))
        self.assertEqual(draft.draft['values']['number'], '147')
        self.assertEqual(draft.draft['values']['total'], '121')
        self.assertFalse(draft.document_id)
        self.assertEqual(supplier.changes.get().channel, 'invoice')
