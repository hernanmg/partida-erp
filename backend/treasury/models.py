from decimal import Decimal

from django.db import models


class FinancialAccount(models.Model):
    company = models.ForeignKey('organization.Company', null=True, on_delete=models.PROTECT)
    @property
    def ledger_balance(self):
        from django.db.models import Sum
        return self.ledger_movements.aggregate(s=Sum('amount'))['s'] or Decimal('0')

    TYPES = [
        ("cash", "Caja"),
        ("bank", "Banco"),
        ("wallet", "Billetera virtual"),
    ]

    name = models.CharField("Nombre", max_length=160)

    account_type = models.CharField(
        "Tipo",
        max_length=20,
        choices=TYPES,
    )

    bank_name = models.CharField(
        "Banco",
        max_length=120,
        blank=True,
    )

    currency = models.CharField(
        "Moneda",
        max_length=3,
        default="ARS",
    )

    accounting_account_code = models.CharField(
        "Cuenta contable",
        max_length=30,
        blank=True,
    )

    overdraft_limit = models.DecimalField(
        "Límite de descubierto",
        max_digits=16,
        decimal_places=2,
        default=0,
    )

    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Caja o cuenta bancaria"
        verbose_name_plural = "Cajas y bancos"

    def __str__(self):
        return self.name


class PaymentInstrument(models.Model):
    TYPES = [
        ("own_check", "Cheque propio"),
        ("own_echeq", "eCheq propio"),
        ("third_party_check", "Cheque de terceros"),
        ("corporate_card", "Tarjeta corporativa"),
        ("bank_loan", "Crédito bancario"),
        ("overdraft", "Descubierto bancario"),
        ("partner_funds", "Fondos / aporte de socio"),
    ]

    STATUS = [
        ("available", "Disponible"),
        ("issued", "Emitido"),
        ("delivered", "Entregado"),
        ("scheduled", "Programado"),
        ("cleared", "Cobrado / debitado"),
        ("rejected", "Rechazado"),
        ("cancelled", "Anulado"),
    ]

    instrument_type = models.CharField(
        "Tipo de instrumento",
        max_length=30,
        choices=TYPES,
    )

    financial_account = models.ForeignKey(
        FinancialAccount,
        on_delete=models.PROTECT,
        related_name="instruments",
        null=True,
        blank=True,
    )

    number = models.CharField(
        "Número / referencia",
        max_length=120,
        blank=True,
    )

    issuer = models.CharField(
        "Emisor / entidad",
        max_length=160,
        blank=True,
    )

    original_issuer = models.CharField(
        "Emisor original",
        max_length=160,
        blank=True,
        help_text="Para cheques de terceros.",
    )

    partner_name = models.CharField(
        "Socio aportante",
        max_length=160,
        blank=True,
    )

    issue_date = models.DateField(
        "Fecha de emisión",
        null=True,
        blank=True,
    )

    due_date = models.DateField(
        "Fecha de vencimiento",
        null=True,
        blank=True,
    )

    amount = models.DecimalField(
        "Importe",
        max_digits=16,
        decimal_places=2,
        default=0,
    )

    interest_amount = models.DecimalField(
        "Intereses",
        max_digits=16,
        decimal_places=2,
        default=0,
    )

    fees_amount = models.DecimalField(
        "Gastos / comisiones",
        max_digits=16,
        decimal_places=2,
        default=0,
    )

    status = models.CharField(
        "Estado",
        max_length=20,
        choices=STATUS,
        default="available",
    )

    notes = models.TextField(
        "Observaciones",
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date", "id"]
        verbose_name = "Instrumento financiero"
        verbose_name_plural = "Instrumentos financieros"

    @property
    def total_financed(self):
        return (
            self.amount
            + self.interest_amount
            + self.fees_amount
        )

    def __str__(self):
        label = self.get_instrument_type_display()

        if self.number:
            return f"{label} · {self.number}"

        return label


class TreasuryMovement(models.Model):
    MOVEMENT_TYPES = [
        ("income", "Ingreso"),
        ("expense", "Egreso"),
        ("transfer", "Transferencia"),
    ]

    SOURCE_TYPES = [
        ("own_funds", "Fondos propios"),
        ("partner_funds", "Fondos de socios"),
        ("bank_loan", "Crédito bancario"),
        ("overdraft", "Descubierto bancario"),
        ("corporate_card", "Tarjeta corporativa"),
        ("third_party_check", "Cheque de terceros"),
    ]

    date = models.DateField("Fecha")

    financial_account = models.ForeignKey(
        FinancialAccount,
        on_delete=models.PROTECT,
        related_name="movements",
    )

    movement_type = models.CharField(
        "Tipo",
        max_length=20,
        choices=MOVEMENT_TYPES,
    )

    source_type = models.CharField(
        "Origen de fondos",
        max_length=30,
        choices=SOURCE_TYPES,
        default="own_funds",
    )

    instrument = models.ForeignKey(
        PaymentInstrument,
        on_delete=models.PROTECT,
        related_name="treasury_movements",
        null=True,
        blank=True,
    )

    concept = models.CharField(
        "Concepto",
        max_length=220,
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

    reference = models.CharField(
        "Referencia",
        max_length=120,
        blank=True,
    )

    due_date = models.DateField(
        "Vencimiento",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Movimiento de tesorería"
        verbose_name_plural = "Movimientos de tesorería"

    @property
    def signed_amount(self):
        if self.movement_type == "income":
            return self.amount

        return -self.amount

    @property
    def total_outflow(self):
        if self.movement_type == "expense":
            return self.amount + self.fees_amount

        return Decimal("0.00")

    def __str__(self):
        return f"{self.date} · {self.concept}"