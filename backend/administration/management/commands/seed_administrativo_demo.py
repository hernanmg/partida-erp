import uuid
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.db import connection,transaction
from django.utils import timezone
from organization.models import Company,BusinessUnit,CostCenter
from suppliers.models import Supplier
from sales.models import Customer
from treasury.models import FinancialAccount
from administration import services as s
from administration.models import Operation

def tax_id(n):
    digits='30'+str(n).zfill(8)
    check=11-sum(int(a)*b for a,b in zip(digits,[5,4,3,2,7,6,5,4,3,2]))%11
    return digits+str(0 if check==11 else 9 if check==10 else check)

class Command(BaseCommand):
    help='Crea exclusivamente un escenario ficticio en la base de demostración aislada.'
    @transaction.atomic
    def handle(self,*args,**options):
        if connection.settings_dict['NAME']!='ia_erp_administrativo_demo_v13' or connection.settings_dict['PORT']!='55435':
            raise RuntimeError('El escenario ficticio solo se crea en la base aislada de demostración.')
        if Operation.objects.exists():
            self.stdout.write('El escenario ya tiene operaciones; se conserva sin sobrescribir.');return
        if Company.objects.exists(): raise RuntimeError('La base contiene maestros previos; no mezclar datos.')
        user=get_user_model().objects.create(username='propietario_demo',is_superuser=True,is_staff=True)
        user.set_unusable_password();user.save()
        company=Company.objects.create(legal_name='Myanmar SAS — DEMO (datos ficticios)',cuit=tax_id(101))
        units=[]
        for code,name in [('IAU','IA Uniformes'),('IAS','IA Sports'),('BIR','Birmania')]:
            unit=BusinessUnit.objects.create(company=company,name=name,code=code)
            center=CostCenter.objects.create(business_unit=unit,name='Administración (DEMO)',code=code+'-ADM')
            units.append((unit,center))
        supplier=Supplier.objects.create(business_name='Textiles Ejemplo — PROVEEDOR FICTICIO',cuit=tax_id(102),email='proveedor@example.test')
        customer=Customer.objects.create(business_name='Cliente Ejemplo — FICTICIO',cuit=tax_id(103),email='cliente@example.test')
        bank=FinancialAccount.objects.create(company=company,name='Banco de demostración ARS',account_type='bank',currency='ARS')
        cash=FinancialAccount.objects.create(company=company,name='Caja de demostración ARS',account_type='cash',currency='ARS')
        usd=FinancialAccount.objects.create(company=company,name='Banco de demostración USD',account_type='bank',currency='USD')
        today=timezone.localdate();unit,center=units[0]
        def key(): return uuid.uuid4()
        for account,amount,fx in [(bank,1000000,1),(cash,50000,1),(usd,1000,1000)]:
            s.opening(key=key(),user=user,date=today-timedelta(days=30),unit=unit,center=center,account=account,amount=amount,exchange_rate=fx)
        def document(flow,number,net,vat,total,unit,center,**extra):
            party=supplier if flow=='purchase' else customer
            data=dict(key=key(),user=user,date=today,unit=unit,center=center,flow=flow,document_type='invoice',letter='A',party=party,
                point_of_sale=1,number=number,due_date=today+timedelta(days=15),currency='ARS',exchange_rate=1,net=net,vat=vat,total=total,
                issuer_cuit=party.cuit if flow=='purchase' else company.cuit,receiver_cuit=company.cuit if flow=='purchase' else party.cuit,
                reviewed=True,notes_text='Escenario ficticio para explorar IA ERP. No usar fiscalmente.')
            data.update(extra);return s.record_document(**data)
        purchase=document('purchase',1,100000,19950,115450,unit,center,discount=5000,taxes=500)
        s.settle(key=key(),user=user,document=purchase,date=today,amount=50000,account=bank,fees=300,reference='DEMO-PAGO-001')
        document('purchase',1,1000,210,1210,unit,center,document_type='credit',related_document=purchase)
        document('purchase',1,500,105,605,unit,center,document_type='debit',related_document=purchase)
        s.settle(key=key(),user=user,document=purchase,date=today,amount=10000,account=bank,method='own_echeq',cheque_number='DEMO-ECHEQ-001',cheque_due_date=today+timedelta(days=30))
        unit2,center2=units[1]
        sale=document('sale',1,200000,39900,229900,unit2,center2,discount=10000)
        s.settle(key=key(),user=user,document=sale,date=today,amount=100000,account=bank,fees=250,reference='DEMO-COBRO-001')
        unit3,center3=units[2]
        document('purchase',2,10000,2100,12100,unit3,center3,date=today-timedelta(days=20),due_date=today-timedelta(days=5))
        s.transfer(key=key(),user=user,date=today,unit=unit,center=center,source=bank,destination=cash,amount=20000,fees=100)
        self.stdout.write('Escenario exclusivamente ficticio creado. Acceso local sin contraseña mediante el lanzador.')
