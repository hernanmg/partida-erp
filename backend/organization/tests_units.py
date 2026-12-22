import json
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse
from administration.tests import Factory
from administration.models import Operation, Document
from administration.forms import Dimensions
from accounting.models import JournalEntry
from closing.forms import ProposalForm
from mobile.business_access import ACCOUNTANT_GROUP, sync_accountant_group
from mobile.models import SecurityEvent
from .models import BusinessUnit, CostCenter


class UnitDirectoryTests(Factory, TestCase):
    def setUp(self):
        self.prepare()
        self.company.legal_name='Myanmar SAS';self.company.cuit='30718772563';self.company.save()
        self.unit.name='IA Uniformes';self.unit.save()
        self.sports=BusinessUnit.objects.create(company=self.company,code='IAS',name='IA Sports')
        self.birmania=BusinessUnit.objects.create(company=self.company,code='BIR',name='Birmania')
        group,_=Group.objects.get_or_create(name=ACCOUNTANT_GROUP);sync_accountant_group()
        self.manager=get_user_model().objects.create_user('contadora',password='only-fictitious-tests')
        self.manager.groups.add(group)
        self.client.force_login(self.manager)
    def create(self,**extra):
        return self.client.post(reverse('business_unit_create'),{**dict(code='NUE',name='Unidad ficticia nueva',description='Prueba aislada',initial_center='Administración'),**extra})
    def toggle(self,unit,state):
        return self.client.post(reverse('business_unit_status',args=[unit.pk]),{'estado':state})
    def test_menu_and_existing_units(self):
        r=self.client.get(reverse('business_units'))
        self.assertContains(r,'Configuración');self.assertContains(r,'+ Nueva unidad de negocio')
        for name in ['IA Uniformes','IA Sports','Birmania']:self.assertContains(r,name)
        self.assertNotContains(r,'Eliminar')
    def test_create_company_center_and_form_selection(self):
        self.assertEqual(self.create().status_code,302)
        unit=BusinessUnit.objects.get(code='NUE');center=unit.cost_centers.get()
        self.assertEqual(unit.company,self.company);self.assertTrue(unit.active)
        self.assertEqual(center.code,'NUE-ADM');self.assertTrue(center.active)
        self.assertIn(unit,Dimensions().fields['unit'].queryset)
        self.assertIn(center,Dimensions().fields['center'].queryset)
        self.assertTrue(SecurityEvent.objects.filter(actor=self.manager,action='unit_created').exists())
    def test_new_unit_can_post_invoice_and_appear_in_reports(self):
        self.create();unit=BusinessUnit.objects.get(code='NUE');center=unit.cost_centers.get()
        doc=self.document(unit=unit,center=center)
        self.assertEqual(doc.operation.company,self.company)
        self.assertEqual(doc.operation.business_unit,unit);self.assertTrue(doc.operation.journal.balanced)
        for route in ['documents','journal_v1','ledger','operations']:
            r=self.client.get(reverse(route),{'unit':unit.pk});self.assertEqual(r.status_code,200);self.assertContains(r,unit.name)
    def test_edit_updates_reports_but_not_operations_or_centers(self):
        self.document()
        before=list(Operation.objects.values());journals=list(JournalEntry.objects.values());centers=list(CostCenter.objects.values())
        r=self.client.post(reverse('business_unit_edit',args=[self.unit.pk]),{'code':'IAU2','name':'Uniformes actualizado','description':'Nombre revisado'})
        self.assertEqual(r.status_code,302)
        self.assertEqual(list(Operation.objects.values()),before);self.assertEqual(list(JournalEntry.objects.values()),journals);self.assertEqual(list(CostCenter.objects.values()),centers)
        self.assertContains(self.client.get(reverse('documents'),{'unit':self.unit.pk}),'Uniformes actualizado')
        self.assertTrue(SecurityEvent.objects.filter(actor=self.manager,action='unit_updated').exists())
    def test_deactivate_keeps_history_and_prevents_new_operations(self):
        doc=self.document();before=list(Operation.objects.values());center_state=self.center.active
        self.assertEqual(self.toggle(self.unit,'inactiva').status_code,302)
        self.unit.refresh_from_db();self.center.refresh_from_db();self.assertFalse(self.unit.active);self.assertEqual(self.center.active,center_state)
        self.assertNotIn(self.unit,Dimensions().fields['unit'].queryset);self.assertNotIn(self.center,Dimensions().fields['center'].queryset)
        self.assertNotIn(self.center,ProposalForm().fields['center'].queryset)
        self.assertContains(self.client.get(reverse('documents'),{'unit':self.unit.pk}),self.unit.name)
        with self.assertRaises(ValidationError):self.document(number=999)
        self.assertEqual(list(Operation.objects.values()),before)
        self.assertTrue(Document.objects.filter(pk=doc.pk).exists())
    def test_stale_active_object_cannot_post_after_deactivation(self):
        self.assertTrue(self.unit.active)
        BusinessUnit.objects.filter(pk=self.unit.pk).update(active=False)
        before=Operation.objects.count()
        with self.assertRaises(ValidationError):self.document()
        self.assertEqual(Operation.objects.count(),before)
    def test_reactivate_restores_choices_without_changing_history(self):
        self.document();before=list(Operation.objects.values())
        self.toggle(self.unit,'inactiva');self.toggle(self.unit,'activa');self.unit.refresh_from_db()
        self.assertTrue(self.unit.active);self.assertIn(self.unit,Dimensions().fields['unit'].queryset)
        self.assertIn(self.center,Dimensions().fields['center'].queryset);self.assertEqual(list(Operation.objects.values()),before)
        count=SecurityEvent.objects.filter(action='unit_reactivated').count();self.toggle(self.unit,'activa');self.assertEqual(SecurityEvent.objects.filter(action='unit_reactivated').count(),count)
    def test_read_only_user_and_server_permissions(self):
        reader=get_user_model().objects.create_user('consulta',password='only-fictitious-tests')
        reader.user_permissions.add(Permission.objects.get(content_type__app_label='organization',codename='view_businessunit'))
        c=Client();c.force_login(reader)
        r=c.get(reverse('business_units'));self.assertEqual(r.status_code,200);self.assertNotContains(r,'+ Nueva');self.assertNotContains(r,'>Editar<');self.assertNotContains(r,'>Desactivar<')
        for route,args,data in [('business_unit_create',[],{}),('business_unit_edit',[self.unit.pk],{}),('business_unit_status',[self.unit.pk],{'estado':'inactiva'})]:
            self.assertEqual(c.post(reverse(route,args=args),data).status_code,403)
        self.assertEqual(Client().get(reverse('business_units')).status_code,302)
    def test_duplicate_codes_and_names_and_invalid_code(self):
        for data in [{'code':'ias','name':'Diferente'},{'code':'NOV','name':' ia sports '},{'code':'mal código','name':'Nueva'}]:
            r=self.client.post(reverse('business_unit_create'),{**data,'description':'','initial_center':'Administración'})
            self.assertEqual(r.status_code,200);self.assertTrue(r.context['form'].errors)
        self.assertFalse(BusinessUnit.objects.filter(code='NOV').exists())
    def test_foreign_company_cannot_be_edited_or_attached(self):
        r=self.create(company=self.company2.pk);self.assertEqual(r.status_code,302)
        self.assertEqual(BusinessUnit.objects.get(code='NUE').company,self.company)
        r=self.client.get(reverse('business_unit_edit',args=[self.unit2.pk]));self.assertEqual(r.status_code,404)
        r=self.toggle(self.unit2,'inactiva');self.assertEqual(r.status_code,404)
    def test_csrf_get_status_and_invalid_state_are_rejected(self):
        c=Client(enforce_csrf_checks=True);c.force_login(self.manager)
        self.assertEqual(c.post(reverse('business_unit_create'),{}).status_code,403)
        self.assertEqual(self.client.get(reverse('business_unit_status',args=[self.unit.pk])).status_code,405)
        self.assertEqual(self.toggle(self.unit,'eliminar').status_code,400)
        self.unit.refresh_from_db();self.assertTrue(self.unit.active)
    def test_physical_delete_is_protected_for_used_unit(self):
        self.document()
        with self.assertRaises(ProtectedError):self.unit.delete()
        self.assertEqual(self.client.delete(reverse('business_unit_edit',args=[self.unit.pk])).status_code,405)
        self.assertEqual(self.client.post(f'/configuracion/unidades/{self.unit.pk}/eliminar/').status_code,404)
    def test_full_long_description_is_audited_without_truncation(self):
        description='"'*220
        self.assertEqual(self.create(description=description).status_code,302)
        parts=[]
        for e in SecurityEvent.objects.filter(action='unit_created'):
            self.assertLessEqual(len(e.detail),240);data=json.loads(e.detail)
            if data['field']=='description' and data['phase']=='actual':parts.append(data)
        self.assertEqual(''.join(p['value'] for p in sorted(parts,key=lambda p:p['part'])),description)
    def test_search_and_inactive_filter(self):
        self.toggle(self.sports,'inactiva')
        r=self.client.get(reverse('business_units'),{'q':'sports','estado':'inactiva'})
        self.assertContains(r,'IA Sports');self.assertNotContains(r,'IA Uniformes')
