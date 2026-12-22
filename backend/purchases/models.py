from decimal import Decimal

from django.db import models

from organization.models import BusinessUnit, CostCenter, Project
from suppliers.models import Supplier


class PurchaseInvoice(models.Model):
    STATUS = [
        ("pending", "Pendiente"),
        ("partial", "Parcial"),
        ("paid", "Pagada"),
    ]

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="purchase_invoices",
        verbose_name="Proveedor",
    )

    business_unit = models.ForeignKey(
    BusinessUnit,
    on_delete=models.PROTECT,
    related_name="purchase_invoices",
    verbose_name="Unidad de negocio",
    null=True,
)
    

    cost_center = models.ForeignKey(
    CostCenter,
    on_delete=models.PROTECT,
    related_name="purchase_invoices",
    verbose_name="Centro de costos",
    null=True,
)
    

    project = models.ForeignKey(
        Project,
        on_delete=models.PROTECT,
        related_name="purchase_invoices",
        verbose_name="Proyecto",
        null=True,
        blank=True,
    )

    invoice_type = models.CharField(
        "Tipo",
        max_length=3,
        default="A",
    )

    point_of_sale = models.PositiveIntegerField(
        "Punto de venta",
    )

    invoice_number = models.PositiveIntegerField(
        "Número",
    )

    issue_date = models.DateField(
        "Fecha de emisión",
    )

    due_date = models.DateField(
        "Vencimiento",
        null=True,
        blank=True,
    )

    net_amount = models.DecimalField(
        "Neto gravado",
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    discount_amount = models.DecimalField(
        "Descuento",
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    vat_amount = models.DecimalField(
        "IVA",
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    other_taxes = models.DecimalField(
        "Otros impuestos",
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    total = models.DecimalField(
        "Total",
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    paid_amount = models.DecimalField(
        "Pagado",
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    status = models.CharField(
        max_length=10,
        choices=STATUS,
        default="pending",
    )

    qr_data = models.TextField(
        "Contenido QR",
        blank=True,
    )

    notes = models.TextField(
        "Observaciones",
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["-issue_date", "-id"]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "supplier",
                    "invoice_type",
                    "point_of_sale",
                    "invoice_number",
                ],
                name="unique_supplier_invoice",
            )
        ]

    @property
    def balance(self):
        return max(
            self.total - self.paid_amount,
            Decimal("0.00"),
        )

    def save(self, *args, **kwargs):
        balance = self.total - self.paid_amount

        if balance <= 0:
            self.status = "paid"
        elif self.paid_amount > 0:
            self.status = "partial"
        else:
            self.status = "pending"

        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.invoice_type} "
            f"{self.point_of_sale:05d}-"
            f"{self.invoice_number:08d}"
        )