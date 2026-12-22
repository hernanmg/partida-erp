import io,csv,json,uuid,zipfile
from decimal import Decimal as D
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from django.test import TestCase,TransactionTestCase,Client
from django.db import connection,close_old_connections,IntegrityError
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from administration.tests import Factory
from administration.models import Operation,Document,Movement
from treasury.models import FinancialAccount
from .models import Period,FiscalDetail,BankFormat,Statement,BankLine,Match,BankProposal,TaxAdjustment,OfficialRow,Event
from . import services as s,imports,exports

class Fixture(Factory):
    def setup_closing(self):
        self.prepare();self.period=Period.objects.create(company=self.company,month=self.today.replace(day=1),technical_opening=0,freely_available_opening=0)
        self.format=BankFormat.objects.create(name='Banco ficticio',mapping=dict(date='Fecha',reference='Referencia',concept='Concepto',debit='Debito',credit='Credito',balance='Saldo'),decimal_separator='.',date_format='%Y-%m-%d')
    def classify(self,doc,**kwargs):
        values=dict(user=self.user,period=self.period,document=doc,exempt=0,untaxed=0,vat_lines=[{'rate':'21','net':str(doc.net-doc.discount),'vat':str(doc.vat)}],taxes={k:'0' for k in s.TAXES},computable=doc.vat if doc.flow=='purchase' else 0,source='Documento ficticio cotejado visualmente');values.update(kwargs);return s.classify(**values)
    def bank_data(self,account=None,extra=None):
        account=account or self.bank;start,end=s.bounds(self.period.month)
        movements=Movement.objects.filter(account=account,operation__date__range=(start,end)).select_related('operation').order_by('operation__date','id')
        opening=Movement.objects.filter(account=account,operation__date__lt=start).aggregate(v=s.Sum('amount'))['v'] or D('0');balance=opening
        out=io.StringIO();writer=csv.writer(out,delimiter=';');writer.writerow(['Fecha','Referencia','Concepto','Debito','Credito','Saldo'])
        for m in movements:
            balance+=m.amount;writer.writerow([m.operation.date.isoformat(),s.exact_reference(m) or f'MOV-{m.pk}',m.operation.kind,str(-m.amount if m.amount<0 else 0),str(m.amount if m.amount>0 else 0),str(balance)])
        if extra:
            balance+=D(str(extra));writer.writerow([self.today.isoformat(),'AJUSTE','Comisión ficticia',str(-extra if extra<0 else 0),str(extra if extra>0 else 0),str(balance)])
        return dict(user=self.user,account=account,format=self.format,data=out.getvalue().encode(),filename='extracto.csv',start=start,end=end,opening=opening,closing=balance)
    def official_data(self,flow):
        out=io.StringIO();writer=csv.writer(out,delimiter=';');writer.writerow(['Fecha','CUIT Emisor','CUIT Receptor','Tipo','Punto de Venta','Numero','Total','Moneda'])
        for d in s.documents(self.period).filter(flow=flow):writer.writerow([d.operation.date.strftime('%d/%m/%Y'),d.issuer_cuit,d.receiver_cuit,s.identity(d).split('|')[2],d.point_of_sale,d.number,str(d.total).replace('.',','),d.currency])
        return out.getvalue().encode()
    def official(self,flow='purchase'):
        return imports.import_official(user=self.user,period=self.period,flow=flow,data=self.official_data(flow),filename='arca.csv')
    def all_match(self,statement):
        for line in statement.lines.all():
            match=next(m for m in s.candidates(line) if m.operation.date==line.date)
            s.match(user=self.user,line=line,movement=match)

class FiscalTests(Fixture,TestCase):
    def setUp(self):self.setup_closing()
    def test_classification_does_not_duplicate_documents_or_original_entries(self):
        d=self.document();before=(Operation.objects.count(),Document.objects.count(),d.operation.journal.debit_total)
        self.classify(d);self.assertEqual(before,(Operation.objects.count(),Document.objects.count(),d.operation.journal.debit_total));self.consistent()
    def test_multi_rate_exempt_untaxed_and_discount_reconcile(self):
        d=self.document(net=250,discount=10,vat=31.50,taxes=7,total=278.50)
        f=self.classify(d,exempt=20,untaxed=20,vat_lines=[dict(rate='21',net='100',vat='21'),dict(rate='10.5',net='100',vat='10.50')],computable=31.50,taxes={**{k:'0' for k in s.TAXES},'vat_perception':'5','gross_income':'2'})
        self.assertEqual(len(f.vat_lines),2);self.assertEqual(s.position(self.period)['result']['direct_credits'],5)
    def test_mismatch_and_unknown_values_are_blocked_atomically(self):
        d=self.document()
        for kwargs in ({'untaxed':1},{'computable':None},{'taxes':{}},{'vat_lines':[dict(rate='21',net='100',vat='20')]},{'vat_lines':[dict(rate='NaN',net='100',vat='21')]}):
            with self.subTest(kwargs=kwargs),self.assertRaises((ValidationError,InvalidOperation)):
                self.classify(d,**kwargs)
        self.assertFalse(FiscalDetail.objects.exists())
    def test_sales_and_credit_notes_have_correct_signs(self):
        d=self.document(flow='sale',net=1000,vat=210,total=1210);self.classify(d)
        n=self.document(flow='sale',document_type='credit',related_document=d);self.classify(n)
        self.assertEqual(s.position(self.period)['result']['debit'],189)
        rows=exports.book_rows(self.period,'sale');self.assertIn(D('-121'),[r[14] for r in rows])
    def test_noncomputable_needs_explicit_approval_and_is_idempotent(self):
        d=self.document();f=self.classify(d,computable=10)
        self.assertTrue(s.position(self.period)['pending']);before=Operation.objects.count()
        op=s.post_noncomputable(user=self.user,detail=f);self.assertEqual(s.post_noncomputable(user=self.user,detail=f).pk,op.pk)
        self.assertEqual(Operation.objects.count(),before+1);self.assertEqual(op.journal.debit_total,11);self.consistent()
        self.assertEqual(s.position(self.period)['result']['credit'],10)
    def test_technical_and_freely_available_balances_stay_separate(self):
        self.classify(self.document());s.add_adjustment(user=self.user,period=self.period,kind='retention',day=self.today,amount=5,reference='CERT-1',reason='Certificado ficticio')
        result=s.position(self.period)['result'];self.assertEqual(result['technical_carry'],21);self.assertEqual(result['free_carry'],5)
    def test_adjustment_duplicate_cross_period_and_permission_denied(self):
        args=dict(user=self.user,period=self.period,kind='perception',day=self.today,amount=5,reference='CERT-1',reason='Certificado')
        s.add_adjustment(**args)
        with self.assertRaises(ValidationError):s.add_adjustment(**args)
        args['reference']='OTHER';args['day']=self.period.month-timedelta(days=1)
        with self.assertRaises(ValidationError):s.add_adjustment(**args)
        args['user']=get_user_model().objects.create_user('reader')
        with self.assertRaises(PermissionDenied):s.add_adjustment(**args)
    def test_official_import_comparison_duplicate_and_missing_document(self):
        d=self.document();self.classify(d);self.official();self.assertFalse(s.official_differences(self.period))
        with self.assertRaises(ValidationError):self.official()
        self.document();self.assertEqual(s.official_differences(self.period)[0][0],'No encontrado en ARCA')
    def test_wrong_company_official_import_rolls_back(self):
        self.document();raw=self.official_data('purchase').replace(self.company.cuit.encode(),self.company2.cuit.encode())
        with self.assertRaises(ValidationError):imports.import_official(user=self.user,period=self.period,flow='purchase',data=raw,filename='arca.csv')
        self.assertFalse(OfficialRow.objects.exists())
    def test_approval_is_invalidated_by_new_document(self):
        self.classify(self.document());self.official();p=s.transition(user=self.user,period=self.period,state='review');p=s.transition(user=self.user,period=p,state='approved');before=p.approved_digest
        self.document();self.assertNotEqual(before,s.period_digest(p))
        with self.assertRaises(ValidationError):s.transition(user=self.user,period=p,state='closed')
    def test_closed_period_blocks_all_new_ledger_operations(self):
        self.period.state='closed';self.period.save()
        with self.assertRaises(ValidationError):self.document()
        with self.assertRaises(ValidationError):self.pay(self.document(date=self.period.month-timedelta(days=2),due_date=self.today))
    def test_official_record_widths_encoding_currency_and_note_sign(self):
        d=self.document();self.classify(d);n=self.document(document_type='credit',related_document=d);self.classify(n);self.official()
        p=s.transition(user=self.user,period=self.period,state='review');p=s.transition(user=self.user,period=p,state='approved')
        files=exports.official_files(p);headers=files['LIBRO_IVA_DIGITAL_COMPRAS_CBTE.txt'].decode('cp1252').splitlines();vat=files['LIBRO_IVA_DIGITAL_COMPRAS_ALICUOTAS.txt'].decode('cp1252').splitlines()
        self.assertTrue(all(len(x)==325 for x in headers));self.assertTrue(all(len(x)==84 for x in vat));self.assertTrue(all(x[224:227]=='PES' for x in headers));self.assertTrue(all('-' not in x for x in headers));self.assertEqual({x[8:11] for x in headers},{'001','003'})
    def test_reports_contain_pending_rows_and_block_spreadsheet_formulas(self):
        self.document(party=self.supplier);result=exports.export_period(self.period,'xlsx')
        from openpyxl import load_workbook
        book=load_workbook(io.BytesIO(result.content));self.assertEqual(book['IVA Compras']['Q2'].value,'Pendiente')
        payload=exports.spreadsheet([('Safe',['Name'],[['=HYPERLINK("bad")']])]);book=load_workbook(io.BytesIO(payload));self.assertNotEqual(book['Safe']['A2'].data_type,'f')
    def test_form_permissions_and_csrf_enforced_by_server(self):
        user=get_user_model().objects.create_user('limited');client=Client();client.force_login(user)
        for url in ['/contadora/','/contadora/mes/nuevo/','/contadora/bancos/importar/']:
            self.assertEqual(client.get(url).status_code,403)
        client=Client(enforce_csrf_checks=True);client.force_login(self.user);self.assertEqual(client.post(f'/contadora/iva/{self.period.pk}/estado/',{'state':'review'}).status_code,403)

class BankTests(Fixture,TestCase):
    def setUp(self):self.setup_closing()
    def test_empty_statements_for_distinct_months_preserve_duplicate_guards(self):
        start1,end1=s.bounds(self.period.month)
        start2,end2=s.bounds((end1+timedelta(days=1)).replace(day=1))
        data=b'Fecha;Referencia;Concepto;Debito;Credito;Saldo\r\n'
        args=dict(user=self.user,account=self.bank,format=self.format,data=data,filename='sin-movimientos.csv',opening=1000,closing=1000,no_activity=True)
        # The selected periods are after all fixture movements, preserving opening funds.
        start1,end1=start2,end2
        start2,end2=s.bounds(end1+timedelta(days=1))
        before=Movement.objects.count()
        first=imports.import_bank(**args,start=start1,end=end1)
        second=imports.import_bank(**args,start=start2,end=end2)
        self.assertNotEqual(first.pk,second.pk)
        self.assertEqual(first.digest,second.digest)
        with self.assertRaises(ValidationError):imports.import_bank(**args,start=start2,end=end2)
        with self.assertRaises(ValidationError):imports.import_bank(**args,start=start2,end=end2+timedelta(days=1))
        self.assertEqual(Movement.objects.count(),before)

    def test_import_validates_all_balances_and_does_not_write_ledger(self):
        args=self.bank_data();before=Movement.objects.count();statement=imports.import_bank(**args)
        self.assertEqual(statement.lines.count(),1);self.assertEqual(Movement.objects.count(),before)
        with self.assertRaises(ValidationError):imports.import_bank(**args)
    def test_invalid_balance_and_duplicate_interval_are_rejected_atomically(self):
        args=self.bank_data();args['closing']+=1
        with self.assertRaises(ValidationError):imports.import_bank(**args)
        self.assertFalse(Statement.objects.exists())
        args=self.bank_data();imports.import_bank(**args);args['data']+=b'\r\n'
        with self.assertRaises(ValidationError):imports.import_bank(**args)
    def test_exact_auto_match_and_repeat_do_not_duplicate(self):
        self.pay(self.document());statement=imports.import_bank(**self.bank_data());before=Movement.objects.count()
        self.assertEqual(s.auto_match(user=self.user,statement=statement),1);self.assertEqual(s.auto_match(user=self.user,statement=statement),0);self.assertEqual(Movement.objects.count(),before)
    def test_probable_without_reference_requires_human(self):
        statement=imports.import_bank(**self.bank_data());self.assertEqual(s.auto_match(user=self.user,statement=statement),0)
        line=statement.lines.get();m=s.candidates(line)[0];s.match(user=self.user,line=line,movement=m);s.match(user=self.user,line=line,movement=m);self.assertEqual(Match.objects.count(),1)
    def test_currency_and_account_cross_match_rejected(self):
        statement=imports.import_bank(**self.bank_data());line=statement.lines.get();foreign=Movement.objects.filter(account=self.otherbank).first()
        foreign=Movement.objects.filter(account=self.cash).first()
        with self.assertRaises(ValidationError):s.match(user=self.user,line=line,movement=foreign)
    def test_close_pending_rejected_then_exact_close_and_guard_new_payment(self):
        statement=imports.import_bank(**self.bank_data())
        with self.assertRaises(ValidationError):s.close_bank(user=self.user,statement=statement)
        self.all_match(statement);s.close_bank(user=self.user,statement=statement)
        with self.assertRaises(ValidationError):self.pay(self.document())
        s.close_bank(user=self.user,statement=statement,reopen_reason='Extracto corregido');self.pay(self.document());self.consistent()
    def test_bank_adjustment_proposal_is_explicit_balanced_idempotent(self):
        statement=imports.import_bank(**self.bank_data(extra=-10));line=statement.lines.order_by('-index').first();before=Operation.objects.count()
        proposal=BankProposal.objects.create(line=line,counterpart=s.ledger.standard('FEE'),center=self.center,reason='Comisión bancaria ficticia',proposed_by=self.user)
        self.assertEqual(Operation.objects.count(),before);op=s.approve_bank_proposal(user=self.user,proposal=proposal);self.assertEqual(s.approve_bank_proposal(user=self.user,proposal=proposal).pk,op.pk)
        self.assertEqual(Operation.objects.count(),before+1);self.assertEqual(op.movements.get().amount,-10);self.assertTrue(op.journal.balanced);self.assertTrue(Match.objects.filter(line=line).exists());self.consistent()
    def test_bank_adjustment_cannot_invent_vat_credit(self):
        statement=imports.import_bank(**self.bank_data(extra=-10));p=BankProposal.objects.create(line=statement.lines.order_by('-index').first(),counterpart=s.ledger.standard('VAT_IN'),center=self.center,reason='No comprobante fiscal',proposed_by=self.user)
        with self.assertRaises(ValidationError):s.approve_bank_proposal(user=self.user,proposal=p)
    def test_xlsx_import_matches_csv(self):
        args=self.bank_data();table=list(csv.reader(io.StringIO(args['data'].decode()),delimiter=';'))
        from openpyxl import Workbook
        wb=Workbook();ws=wb.active
        for row in table:ws.append(row)
        out=io.BytesIO();wb.save(out);args.update(data=out.getvalue(),filename='bank.xlsx');self.assertEqual(imports.import_bank(**args).lines.count(),1)
    def test_same_internal_transfer_creates_two_ledger_legs_not_two_transfers(self):
        target=FinancialAccount.objects.create(company=self.company,name='Segundo banco',currency='ARS',account_type='bank')
        op=s.ledger.transfer(key=uuid.uuid4(),user=self.user,date=self.today,unit=self.unit,center=self.center,source=self.bank,destination=target,amount=100)
        for account in (self.bank,target):
            st=imports.import_bank(**self.bank_data(account=account));self.all_match(st)
        self.assertEqual(op.movements.count(),2);self.assertEqual(Match.objects.filter(movement__operation=op).count(),2);self.consistent()
    def test_unmatch_keeps_audit_and_does_not_change_ledger(self):
        st=imports.import_bank(**self.bank_data());self.all_match(st);before=Movement.objects.count();s.unmatch(user=self.user,line=st.lines.get(),reason='Revisión de referencia')
        self.assertEqual(Movement.objects.count(),before);self.assertTrue(Event.objects.filter(action='bank_match_reversed').exists())

class ConcurrentBank(Fixture,TransactionTestCase):
    reset_sequences=True
    def setUp(self):self.setup_closing()
    def test_simultaneous_match_retries_keep_one_link(self):
        statement=imports.import_bank(**self.bank_data());line=statement.lines.get();movement=s.candidates(line)[0];uid=self.user.pk
        def run(_):
            close_old_connections()
            try:return s.match(user=get_user_model().objects.get(pk=uid),line=BankLine.objects.get(pk=line.pk),movement=Movement.objects.get(pk=movement.pk)).pk
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(run,range(2)))
        self.assertEqual(results[0],results[1]);self.assertEqual(Match.objects.count(),1)

from decimal import InvalidOperation
