from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import models, connection
from django.db.models import Sum, Q

class Account(models.Model):
    TYPES = [('asset','Activo'),('liability','Pasivo'),('equity','Patrimonio neto'),('income','Ingresos'),('expense','Egresos')]
    code = models.CharField('Código',max_length=30,unique=True)
    name = models.CharField('Nombre',max_length=180)
    account_type = models.CharField('Tipo',max_length=20,choices=TYPES)
    parent = models.ForeignKey('self',null=True,blank=True,on_delete=models.PROTECT,related_name='children')
    imputable = models.BooleanField('Imputable',default=True)
    active = models.BooleanField('Activa',default=True)
    class Meta:
        ordering = ['code']
    def __str__(self): return f'{self.code} · {self.name}'

class JournalEntry(models.Model):
    date = models.DateField('Fecha')
    number = models.PositiveIntegerField('Número',unique=True,null=True,blank=True)
    description = models.CharField('Concepto',max_length=240)
    reference = models.CharField('Referencia',max_length=120,blank=True)
    posted = models.BooleanField('Contabilizado',default=False)
    company = models.ForeignKey('organization.Company',null=True,on_delete=models.PROTECT)
    business_unit = models.ForeignKey('organization.BusinessUnit',null=True,on_delete=models.PROTECT)
    cost_center = models.ForeignKey('organization.CostCenter',null=True,on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-date','-number']
    def save(self,*args,**kwargs):
        if self.pk and JournalEntry.objects.filter(pk=self.pk,posted=True).exists():
            raise ValidationError('El asiento contabilizado es inmutable.')
        if self.posted:
            raise ValidationError('Contabilice mediante el servicio de partida doble.')
        if self.number is None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nextval('iaerp_journal_number_seq')")
                self.number = cursor.fetchone()[0]
        super().save(*args,**kwargs)
    def delete(self,*args,**kwargs):
        if self.posted: raise ValidationError('No se elimina un asiento contabilizado.')
        super().delete(*args,**kwargs)
    @property
    def debit_total(self): return self.lines.aggregate(s=Sum('debit'))['s'] or Decimal('0')
    @property
    def credit_total(self): return self.lines.aggregate(s=Sum('credit'))['s'] or Decimal('0')
    @property
    def balanced(self): return self.debit_total == self.credit_total
    def __str__(self): return f'Asiento {self.number} · {self.date}'

class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry,on_delete=models.CASCADE,related_name='lines')
    account = models.ForeignKey(Account,on_delete=models.PROTECT)
    detail = models.CharField('Detalle',max_length=220,blank=True)
    debit = models.DecimalField('Debe',max_digits=16,decimal_places=2,default=0)
    credit = models.DecimalField('Haber',max_digits=16,decimal_places=2,default=0)
    class Meta:
        ordering = ['id']
        constraints = [models.CheckConstraint(condition=(Q(debit__gt=0,credit=0)|Q(debit=0,credit__gt=0)),name='journal_one_positive_side')]
    def clean(self):
        if self.debit < 0 or self.credit < 0 or bool(self.debit) == bool(self.credit):
            raise ValidationError('La línea debe tener un importe positivo en Debe o Haber, exclusivamente.')
        if not self.account.active or not self.account.imputable:
            raise ValidationError('La cuenta debe estar activa y ser imputable.')
    def save(self,*args,**kwargs):
        if self.entry.posted: raise ValidationError('El asiento contabilizado es inmutable.')
        self.full_clean()
        super().save(*args,**kwargs)
