import json
from decimal import Decimal
from django.core.management.base import BaseCommand,CommandError
from django.db import connection
from django.db.models import Sum
from accounting.models import JournalEntry,JournalLine
from organization.models import Company
from treasury.models import FinancialAccount
from administration.models import Document,Operation,Movement,Cheque,Settlement,AuditEvent

class Command(BaseCommand):
    help='Conciliación de circuitos sobre la demostración ficticia aislada.'
    def handle(self,*args,**options):
        if connection.settings_dict['PORT']!='55435' or not connection.settings_dict['NAME'].startswith(('ia_erp_administrativo_demo_v13','test_ia_erp_administrativo_demo_v13')):
            raise CommandError('Control limitado al entorno de demostración aislado.')
        zero=Decimal('0');checks=0
        def require(value,message):
            nonlocal checks
            checks+=1
            if not value: raise CommandError(message)
        for entry in JournalEntry.objects.filter(posted=True):
            require(entry.debit_total==entry.credit_total and entry.debit_total>0,'Partida doble inconsistente.')
        require(not Operation.objects.filter(journal__isnull=True).exists(),'Operación sin asiento.')
        require(Operation.objects.count()==AuditEvent.objects.count(),'Auditoría incompleta.')
        for doc in Document.objects.exclude(document_type='credit'):
            require(doc.balance>=0 and doc.base_balance>=0,'Cuenta corriente negativa.')
            require(doc.balance!=0 or doc.base_balance==0,'Residuo contable en un comprobante saldado.')
        for company in Company.objects.all():
            for flow,code,sign in [('purchase','2.1.01',-1),('sale','1.1.05',1)]:
                docs=Document.objects.filter(company=company,flow=flow)
                expected=sum((d.base_total*(-1 if d.document_type=='credit' else 1) for d in docs),zero)
                expected-=Settlement.objects.filter(document__in=docs).aggregate(s=Sum('debt_base'))['s'] or zero
                ledger=JournalLine.objects.filter(entry__company=company,entry__posted=True,account__code=code).aggregate(d=Sum('debit'),c=Sum('credit'))
                actual=((ledger['d'] or zero)-(ledger['c'] or zero))*sign
                require(actual==expected,'Cuenta corriente y mayor no coinciden.')
            for kind,code in [('own_check','2.1.02'),('own_echeq','2.1.04')]:
                expected=sum((c.settlement.debt_base for c in Cheque.objects.filter(financial_account__company=company,kind=kind,status='delivered')),zero)
                ledger=JournalLine.objects.filter(entry__company=company,entry__posted=True,account__code=code).aggregate(d=Sum('debit'),c=Sum('credit'))
                require(expected==(ledger['c'] or zero)-(ledger['d'] or zero),'Instrumentos y obligación contable no coinciden.')
        for bank in FinancialAccount.objects.filter(currency='ARS'):
            ledger=JournalLine.objects.filter(entry__posted=True,account__code=f'1.1.10.{bank.pk}').aggregate(d=Sum('debit'),c=Sum('credit'))
            require(bank.ledger_balance==(ledger['d'] or zero)-(ledger['c'] or zero),'Caja/banco y mayor no coinciden.')
        self.stdout.write(json.dumps({'success':True,'reconciliation_checks':checks,'operations':Operation.objects.count(),'posted_journals':JournalEntry.objects.filter(posted=True).count(),'synthetic_database_only':True}))
