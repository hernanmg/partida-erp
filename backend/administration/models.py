import uuid
from decimal import Decimal
from django.db import models
from django.db.models import Sum
from django.core.exceptions import ValidationError

class Immutable(models.Model):
    class Meta:
        abstract = True
    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('Registro contabilizado: no se puede modificar. Registre un ajuste vinculado.')
        super().save(*args, **kwargs)
    def delete(self, *args, **kwargs):
        raise ValidationError('Los registros contables no se eliminan.')

class Operation(models.Model):
    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    fingerprint = models.CharField(max_length=64)
    details = models.JSONField(default=dict)
    kind = models.CharField(max_length=30)
    date = models.DateField()
    company = models.ForeignKey('organization.Company', on_delete=models.PROTECT)
    business_unit = models.ForeignKey('organization.BusinessUnit', on_delete=models.PROTECT)
    cost_center = models.ForeignKey('organization.CostCenter', on_delete=models.PROTECT)
    journal = models.OneToOneField('accounting.JournalEntry', null=True, on_delete=models.PROTECT)
    created_by = models.ForeignKey('auth.User', on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-id']

class Document(Immutable):
    FLOWS = [('purchase','Compra'),('sale','Venta')]
    TYPES = [('invoice','Factura'),('credit','Nota de crédito'),('debit','Nota de débito')]
    operation = models.OneToOneField(Operation, on_delete=models.PROTECT, related_name='document')
    company = models.ForeignKey('organization.Company', on_delete=models.PROTECT)
    party_name = models.CharField(max_length=180)
    flow = models.CharField(max_length=10, choices=FLOWS)
    document_type = models.CharField(max_length=10, choices=TYPES, default='invoice')
    letter = models.CharField(max_length=1, choices=[(x,x) for x in 'ABCM'])
    supplier = models.ForeignKey('suppliers.Supplier', null=True, blank=True, on_delete=models.PROTECT)
    customer = models.ForeignKey('sales.Customer', null=True, blank=True, on_delete=models.PROTECT)
    point_of_sale = models.PositiveIntegerField('Punto de venta')
    number = models.PositiveIntegerField('Número')
    due_date = models.DateField('Vencimiento')
    currency = models.CharField('Moneda', max_length=3, choices=[('ARS','Pesos'),('USD','Dólares')], default='ARS')
    exchange_rate = models.DecimalField('Cotización ARS por unidad', max_digits=18, decimal_places=6, default=1)
    net = models.DecimalField('Neto antes del descuento', max_digits=16, decimal_places=2)
    discount = models.DecimalField('Descuento', max_digits=16, decimal_places=2, default=0)
    vat = models.DecimalField('IVA', max_digits=16, decimal_places=2, default=0)
    taxes = models.DecimalField('Otros impuestos (ver supuesto contable)', max_digits=16, decimal_places=2, default=0)
    total = models.DecimalField('Total', max_digits=16, decimal_places=2)
    base_total = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    related_document = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='notes')
    issuer_cuit = models.CharField('CUIT emisor', max_length=11)
    receiver_cuit = models.CharField('CUIT receptor', max_length=11)
    notes_text = models.TextField('Observaciones', blank=True)
    class Meta:
        ordering = ['-id']
        constraints = [models.CheckConstraint(condition=models.Q(total__gt=0,net__gte=0,discount__gte=0,vat__gte=0,taxes__gte=0,exchange_rate__gt=0), name='document_positive_amounts'),
            models.CheckConstraint(condition=(models.Q(flow='purchase',supplier__isnull=False,customer__isnull=True)|models.Q(flow='sale',supplier__isnull=True,customer__isnull=False)), name='document_party_flow'),
            models.CheckConstraint(condition=models.Q(total=models.F('net')-models.F('discount')+models.F('vat')+models.F('taxes'),discount__lte=models.F('net')),name='document_total_formula'),
            models.UniqueConstraint(fields=['company','supplier','document_type','letter','point_of_sale','number'], condition=models.Q(flow='purchase'), name='unique_purchase_v1'),
            models.UniqueConstraint(fields=['company','document_type','letter','point_of_sale','number'],condition=models.Q(flow='sale'),name='unique_sale_v1')]
    @property
    def party(self):
        return self.supplier if self.flow == 'purchase' else self.customer
    @property
    def paid(self):
        return self.settlements.aggregate(s=Sum('amount'))['s'] or Decimal('0')
    @property
    def credited(self):
        return self.notes.filter(document_type='credit').aggregate(s=Sum('total'))['s'] or Decimal('0')
    @property
    def balance(self):
        return Decimal('0') if self.document_type == 'credit' else self.total - self.paid - self.credited
    @property
    def base_balance(self):
        paid=self.settlements.aggregate(s=Sum('debt_base'))['s'] or Decimal('0')
        credits=self.notes.filter(document_type='credit').aggregate(s=Sum('base_total'))['s'] or Decimal('0')
        return self.base_total-paid-credits
    def __str__(self):
        return f'{self.get_document_type_display()} {self.letter} {self.point_of_sale:05d}-{self.number:08d}'

class Cheque(models.Model):
    TYPES = [('own_check','Cheque físico'),('own_echeq','eCheq')]
    financial_account = models.ForeignKey('treasury.FinancialAccount', on_delete=models.PROTECT)
    number = models.CharField('Número / identificación', max_length=100)
    kind = models.CharField('Tipo', max_length=20, choices=TYPES)
    due_date = models.DateField('Vencimiento')
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    status = models.CharField(max_length=10, default='delivered')
    clearing = models.OneToOneField(Operation, null=True, on_delete=models.PROTECT, related_name='cleared_cheque')
    class Meta:
        constraints = [models.UniqueConstraint(fields=['financial_account','number'], name='unique_cheque_identifier')]
    def __str__(self):
        return f'{self.get_kind_display()} {self.number}'

class Settlement(Immutable):
    operation = models.OneToOneField(Operation, on_delete=models.PROTECT, related_name='settlement')
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name='settlements')
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    debt_base = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    fees = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    interest = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=6, default=1)
    method = models.CharField(max_length=20)
    reference = models.CharField(max_length=120, blank=True)
    account = models.ForeignKey('treasury.FinancialAccount', on_delete=models.PROTECT)
    cheque = models.OneToOneField(Cheque, null=True, on_delete=models.PROTECT, related_name='settlement')
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0,fees__gte=0,interest__gte=0,exchange_rate__gt=0), name='settlement_positive'),models.UniqueConstraint(fields=['account','reference'],condition=~models.Q(reference=''),name='unique_bank_settlement_reference')]

class Movement(Immutable):
    operation = models.ForeignKey(Operation, on_delete=models.PROTECT, related_name='movements')
    account = models.ForeignKey('treasury.FinancialAccount', on_delete=models.PROTECT, related_name='ledger_movements')
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    class Meta:
        constraints = [models.CheckConstraint(condition=~models.Q(amount=0), name='movement_not_zero')]

class InboxItem(models.Model):
    file = models.FileField('PDF', upload_to='revision/%Y/%m/', blank=True)
    qr = models.TextField('Contenido QR', blank=True)
    suggestions = models.JSONField(default=dict)
    draft = models.JSONField(default=dict, blank=True)
    warnings = models.TextField(blank=True)
    document = models.OneToOneField(Document, null=True, on_delete=models.PROTECT)
    created_by = models.ForeignKey('auth.User', on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

class ReceiptRevision(Immutable):
    inbox = models.ForeignKey(InboxItem, on_delete=models.CASCADE, related_name='revisions')
    actor = models.ForeignKey('auth.User', on_delete=models.PROTECT)
    action = models.CharField(max_length=24, choices=[
        ('reading', 'Lectura conservada'), ('draft', 'Borrador guardado'),
        ('proposal', 'Propuesta del equipo'), ('supplier_link', 'Proveedor seleccionado'),
        ('confirmed', 'Contabilización confirmada'),
    ])
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class AuditEvent(Immutable):
    operation = models.OneToOneField(Operation, on_delete=models.PROTECT)
    actor = models.ForeignKey('auth.User', on_delete=models.PROTECT)
    action = models.CharField(max_length=60)
    timestamp = models.DateTimeField(auto_now_add=True)
