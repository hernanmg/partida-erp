from django.db import models
from django.db.models import Q
from administration.models import Immutable

class Period(models.Model):
    company=models.ForeignKey('organization.Company',on_delete=models.PROTECT)
    month=models.DateField()
    state=models.CharField(max_length=12,default='open',choices=[('open','En preparación'),('review','En revisión'),('approved','Aprobado'),('closed','Cerrado')])
    technical_opening=models.DecimalField(max_digits=18,decimal_places=2,null=True,blank=True)
    freely_available_opening=models.DecimalField(max_digits=18,decimal_places=2,null=True,blank=True)
    approved_digest=models.CharField(max_length=64,blank=True)
    snapshot=models.JSONField(default=dict)
    reviewed_by=models.ForeignKey('auth.User',null=True,on_delete=models.PROTECT,related_name='+')
    closed_at=models.DateTimeField(null=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['company','month'],name='closing_company_month')]
        permissions=[('manage_tax','Preparar IVA y conciliaciones'),('approve_close','Aprobar ajustes y cierres'),('read_reports','Consultar informes contables')]
    def __str__(self):return f'{self.company} · {self.month:%Y-%m}'

class FiscalDetail(models.Model):
    document=models.OneToOneField('administration.Document',on_delete=models.PROTECT,related_name='fiscal')
    period=models.ForeignKey(Period,on_delete=models.PROTECT,related_name='fiscal_details')
    exempt=models.DecimalField(max_digits=18,decimal_places=2)
    untaxed=models.DecimalField(max_digits=18,decimal_places=2)
    vat_lines=models.JSONField(default=list)
    taxes=models.JSONField(default=dict)
    computable=models.DecimalField(max_digits=18,decimal_places=2)
    source=models.CharField(max_length=240)
    reviewed_by=models.ForeignKey('auth.User',on_delete=models.PROTECT)
    reviewed_at=models.DateTimeField(auto_now=True)
    adjustment=models.OneToOneField('administration.Operation',null=True,on_delete=models.PROTECT,related_name='+')

class TaxAdjustment(Immutable):
    period=models.ForeignKey(Period,on_delete=models.PROTECT,related_name='adjustments')
    kind=models.CharField(max_length=12,choices=[('debit','Ajuste al débito'),('credit','Ajuste al crédito'),('retention','Retención IVA sufrida'),('perception','Percepción IVA sufrida'),('payment','Pago a cuenta'),('free_use','Uso de libre disponibilidad')])
    date=models.DateField()
    amount=models.DecimalField(max_digits=18,decimal_places=2)
    reference=models.CharField(max_length=160)
    reason=models.CharField(max_length=240)
    actor=models.ForeignKey('auth.User',on_delete=models.PROTECT)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['period','kind','reference'],name='unique_tax_certificate'),models.CheckConstraint(condition=Q(amount__gt=0),name='tax_adjustment_positive')]

class OfficialBatch(models.Model):
    period=models.ForeignKey(Period,on_delete=models.PROTECT,related_name='official_batches')
    digest=models.CharField(max_length=64)
    flow=models.CharField(max_length=10)
    imported_by=models.ForeignKey('auth.User',on_delete=models.PROTECT)
    imported_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['period','flow','digest'],name='unique_official_file')]

class OfficialRow(models.Model):
    batch=models.ForeignKey(OfficialBatch,on_delete=models.PROTECT,related_name='rows')
    identity=models.CharField(max_length=100)
    date=models.DateField()
    total=models.DecimalField(max_digits=18,decimal_places=2)
    currency=models.CharField(max_length=3)
    raw=models.JSONField(default=dict)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['batch','identity'],name='unique_official_identity')]

class BankFormat(models.Model):
    name=models.CharField(max_length=100,unique=True)
    mapping=models.JSONField(default=dict)
    decimal_separator=models.CharField(max_length=1,default=',')
    date_format=models.CharField(max_length=30,default='%d/%m/%Y')
    description=models.CharField(max_length=240,blank=True)
    def __str__(self):return self.name

class Statement(models.Model):
    account=models.ForeignKey('treasury.FinancialAccount',on_delete=models.PROTECT)
    start=models.DateField()
    end=models.DateField()
    opening=models.DecimalField(max_digits=18,decimal_places=2)
    closing=models.DecimalField(max_digits=18,decimal_places=2)
    digest=models.CharField(max_length=64)
    imported_by=models.ForeignKey('auth.User',on_delete=models.PROTECT)
    imported_at=models.DateTimeField(auto_now_add=True)
    closed_at=models.DateTimeField(null=True)
    closed_by=models.ForeignKey('auth.User',null=True,on_delete=models.PROTECT,related_name='+')
    class Meta:
        constraints=[models.UniqueConstraint(fields=['account','start','end','digest'],name='unique_statement_file'),models.CheckConstraint(condition=Q(end__gte=models.F('start')),name='statement_dates')]
    def __str__(self):return f'{self.account} · {self.start} / {self.end}'

class BankLine(models.Model):
    statement=models.ForeignKey(Statement,on_delete=models.PROTECT,related_name='lines')
    index=models.PositiveIntegerField()
    date=models.DateField()
    reference=models.CharField(max_length=160,blank=True)
    concept=models.CharField(max_length=240)
    amount=models.DecimalField(max_digits=18,decimal_places=2)
    balance=models.DecimalField(max_digits=18,decimal_places=2,null=True)
    category=models.CharField(max_length=30,default='pending')
    class Meta:
        ordering=['index']
        constraints=[models.UniqueConstraint(fields=['statement','index'],name='unique_statement_line'),models.CheckConstraint(condition=~Q(amount=0),name='bank_line_not_zero')]

class Match(models.Model):
    line=models.OneToOneField(BankLine,on_delete=models.PROTECT,related_name='match')
    movement=models.OneToOneField('administration.Movement',on_delete=models.PROTECT,related_name='bank_match')
    actor=models.ForeignKey('auth.User',on_delete=models.PROTECT)
    at=models.DateTimeField(auto_now_add=True)
    automatic=models.BooleanField(default=False)

class BankProposal(models.Model):
    line=models.OneToOneField(BankLine,on_delete=models.PROTECT,related_name='proposal')
    counterpart=models.ForeignKey('accounting.Account',on_delete=models.PROTECT)
    center=models.ForeignKey('organization.CostCenter',on_delete=models.PROTECT)
    exchange_rate=models.DecimalField(max_digits=18,decimal_places=6,default=1)
    reason=models.CharField(max_length=240)
    proposed_by=models.ForeignKey('auth.User',on_delete=models.PROTECT,related_name='+')
    operation=models.OneToOneField('administration.Operation',null=True,on_delete=models.PROTECT)
    approved_by=models.ForeignKey('auth.User',null=True,on_delete=models.PROTECT,related_name='+')

class CheckEvent(Immutable):
    instrument=models.ForeignKey('treasury.PaymentInstrument',on_delete=models.PROTECT,related_name='history')
    state=models.CharField(max_length=20)
    date=models.DateField()
    reason=models.CharField(max_length=240)
    actor=models.ForeignKey('auth.User',on_delete=models.PROTECT)
    movement=models.OneToOneField('administration.Movement',null=True,on_delete=models.PROTECT)

class Event(Immutable):
    actor=models.ForeignKey('auth.User',on_delete=models.PROTECT)
    action=models.CharField(max_length=80)
    target=models.CharField(max_length=100)
    detail=models.JSONField(default=dict)
    at=models.DateTimeField(auto_now_add=True)
