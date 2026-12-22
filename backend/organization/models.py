from django.db import models


class Company(models.Model):
    legal_name = models.CharField("Razón social", max_length=180)
    cuit = models.CharField("CUIT", max_length=13, unique=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.legal_name} - {self.cuit}"


class BusinessUnit(models.Model):
    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="business_units",
    )

    name = models.CharField(
        "Nombre",
        max_length=120,
    )

    code = models.CharField(
        "Código",
        max_length=20,
        unique=True,
    )

    description = models.CharField(
        "Descripción",
        max_length=220,
        blank=True,
    )

    active = models.BooleanField(
        "Activa",
        default=True,
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Unidad de negocio"
        verbose_name_plural = "Unidades de negocio"

    def __str__(self):
        return self.name


class CostCenter(models.Model):
    business_unit = models.ForeignKey(
        BusinessUnit,
        on_delete=models.PROTECT,
        related_name="cost_centers",
        null=True,
        blank=True,
    )

    code = models.CharField(
        "Código",
        max_length=30,
        unique=True,
    )

    name = models.CharField(
        "Nombre",
        max_length=140,
    )

    active = models.BooleanField(
        "Activo",
        default=True,
    )

    class Meta:
        ordering = ["code"]
        verbose_name = "Centro de costos"
        verbose_name_plural = "Centros de costos"

    def __str__(self):
        unidad = self.business_unit.name if self.business_unit else "General"
        return f"{unidad} - {self.name}"


class Project(models.Model):
    business_unit = models.ForeignKey(
        BusinessUnit,
        on_delete=models.PROTECT,
        related_name="projects",
    )

    name = models.CharField(
        "Nombre",
        max_length=180,
    )

    client_name = models.CharField(
        "Cliente",
        max_length=180,
        blank=True,
    )
    customer = models.ForeignKey(
        "sales.Customer",
        on_delete=models.PROTECT,
        related_name="projects",
        null=True,
        blank=True,
        verbose_name="Cliente",
    )
    code = models.CharField(
        "Código",
        max_length=40,
        unique=True,
    )

    active = models.BooleanField(
        "Activo",
        default=True,
    )

    class Meta:
        ordering = ["-id"]
        verbose_name = "Proyecto"
        verbose_name_plural = "Proyectos"

    def __str__(self):
        if self.customer:
            return f"{self.name} - {self.customer.business_name}"
        return self.name