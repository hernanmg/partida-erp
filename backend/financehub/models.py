from django.conf import settings
from django.db import models
from organization.models import BusinessUnit, CostCenter, Project
from suppliers.models import Supplier
from purchases.models import PurchaseInvoice
from sales.models import SalesInvoice
from treasury.models import FinancialAccount

class IncomingInvoice(models.Model):
    STATUS=[('received','Recibida'),('parsed','QR leído'),('review','Requiere revisión'),('approved','Aprobada'),('duplicate','Duplicada'),('rejected','Rechazada')]
    SOURCE=[('upload','Carga manual'),('camera','Cámara / QR'),('whatsapp','WhatsApp')]
    source=models.CharField('Origen',max_length=20,choices=SOURCE,default='upload')
    file=models.FileField('Archivo',upload_to='incoming_invoices/%Y/%m/',blank=True)
    original_name=models.CharField('Nombre original',max_length=240,blank=True)
    sender_phone=models.CharField('Teléfono remitente',max_length=40,blank=True)
    qr_raw=models.TextField('Contenido QR',blank=True)
    issuer_cuit=models.CharField('CUIT emisor',max_length=13,blank=True)
    receiver_cuit=models.CharField('CUIT receptor',max_length=13,blank=True)
    issue_date=models.DateField('Fecha',null=True,blank=True)
    invoice_type_code=models.PositiveIntegerField('Código comprobante',null=True,blank=True)
    point_of_sale=models.PositiveIntegerField('Punto de venta',null=True,blank=True)
    invoice_number=models.PositiveIntegerField('Número',null=True,blank=True)
    currency=models.CharField('Moneda',max_length=5,default='PES')
    exchange_rate=models.DecimalField('Cotización',max_digits=14,decimal_places=6,default=1)
    total=models.DecimalField('Total',max_digits=16,decimal_places=2,default=0)
    authorization_type=models.CharField('Tipo autorización',max_length=10,blank=True)
    authorization_code=models.CharField('CAE / CAEA',max_length=30,blank=True)
    supplier=models.ForeignKey(Supplier,on_delete=models.PROTECT,null=True,blank=True)
    business_unit=models.ForeignKey(BusinessUnit,on_delete=models.PROTECT,null=True,blank=True)
    cost_center=models.ForeignKey(CostCenter,on_delete=models.PROTECT,null=True,blank=True)
    project=models.ForeignKey(Project,on_delete=models.PROTECT,null=True,blank=True)
    net_amount=models.DecimalField('Neto gravado',max_digits=16,decimal_places=2,default=0)
    discount_amount=models.DecimalField('Descuento',max_digits=16,decimal_places=2,default=0)
    vat_amount=models.DecimalField('IVA',max_digits=16,decimal_places=2,default=0)
    other_taxes=models.DecimalField('Otros impuestos',max_digits=16,decimal_places=2,default=0)
    due_date=models.DateField('Vencimiento',null=True,blank=True)
    expense_account_code=models.CharField('Cuenta de gasto',max_length=30,default='5.1.01')
    status=models.CharField(max_length=20,choices=STATUS,default='received')
    confidence=models.PositiveIntegerField('Confianza',default=0)
    error_message=models.TextField('Observación de procesamiento',blank=True)
    purchase_invoice=models.OneToOneField(PurchaseInvoice,on_delete=models.SET_NULL,null=True,blank=True,related_name='incoming_source')
    received_at=models.DateTimeField(auto_now_add=True)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True)
    class Meta:
        ordering=['-received_at']
        verbose_name='Factura recibida'; verbose_name_plural='Facturas recibidas'
    @property
    def calculated_total(self): return self.net_amount-self.discount_amount+self.vat_amount+self.other_taxes
    def __str__(self): return self.original_name or f'Factura recibida #{self.pk}'

class SupplierPayment(models.Model):
    PAYMENT_METHODS = [
        ("transfer", "Transferencia bancaria"),
        ("cash", "Efectivo"),
        ("own_check", "Cheque propio"),
        ("own_echeq", "eCheq propio"),
        ("third_party_check", "Cheque de terceros"),
        ("corporate_card", "Tarjeta corporativa"),
        ("bank_loan", "Crédito bancario"),
        ("overdraft", "Descubierto bancario"),
        ("partner_funds", "Fondos / aporte de socio"),
    ]

    FUNDING_SOURCES = [
        ("own_funds", "Fondos propios"),
        ("partner_funds", "Fondos de socios"),
        ("bank_loan", "Crédito bancario"),
        ("overdraft", "Descubierto bancario"),
        ("corporate_card", "Tarjeta corporativa"),
        ("third_party_check", "Cheque de terceros"),
    ]

    STATUS = [
        ("scheduled", "Programado"),
        ("issued", "Emitido"),
        ("delivered", "Entregado"),
        ("completed", "Pagado"),
        ("rejected", "Rechazado"),
        ("cancelled", "Anulado"),
    ]

    purchase_invoice = models.ForeignKey(
        PurchaseInvoice,
        on_delete=models.PROTECT,
        related_name="payments",
    )

    financial_account = models.ForeignKey(
        FinancialAccount,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )

    instrument = models.ForeignKey(
        "treasury.PaymentInstrument",
        on_delete=models.PROTECT,
        related_name="supplier_payments",
        null=True,
        blank=True,
    )

    date = models.DateField("Fecha")

    due_date = models.DateField(
        "Fecha de vencimiento",
        null=True,
        blank=True,
    )

    amount = models.DecimalField(
        "Importe",
        max_digits=16,
        decimal_places=2,
    )

    fees_amount = models.DecimalField(
        "Gastos / comisiones",
        max_digits=16,
        decimal_places=2,
        default=0,
    )

    method = models.CharField(
        "Medio de pago",
        max_length=30,
        choices=PAYMENT_METHODS,
        default="transfer",
    )

    funding_source = models.CharField(
        "Origen de fondos",
        max_length=30,
        choices=FUNDING_SOURCES,
        default="own_funds",
    )

    status = models.CharField(
        "Estado",
        max_length=20,
        choices=STATUS,
        default="completed",
    )

    reference = models.CharField(
        "Referencia",
        max_length=140,
        blank=True,
    )

    notes = models.TextField(
        "Observaciones",
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Pago a proveedor"
        verbose_name_plural = "Pagos a proveedores"

    def __str__(self):
        return f"{self.purchase_invoice} · {self.amount} · {self.get_method_display()}"

class CustomerCollection(models.Model):
    sales_invoice=models.ForeignKey(SalesInvoice,on_delete=models.PROTECT,related_name='collections')
    financial_account=models.ForeignKey(FinancialAccount,on_delete=models.PROTECT)
    date=models.DateField('Fecha')
    amount=models.DecimalField('Importe',max_digits=16,decimal_places=2)
    method=models.CharField('Medio de cobro',max_length=80,default='Transferencia')
    reference=models.CharField('Referencia',max_length=140,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta: ordering=['-date','-id']; verbose_name='Cobranza'; verbose_name_plural='Cobranzas'

class ManagementAlert(models.Model):
    LEVELS=[('info','Información'),('warning','Advertencia'),('critical','Crítica')]
    level=models.CharField(max_length=12,choices=LEVELS,default='info')
    title=models.CharField(max_length=180); message=models.TextField(); resolved=models.BooleanField(default=False); created_at=models.DateTimeField(auto_now_add=True)
    class Meta: ordering=['resolved','-created_at']
