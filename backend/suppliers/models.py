from django.db import models
class Supplier(models.Model):
 TAX_CONDITIONS=[('RI','Responsable Inscripto'),('MT','Monotributista'),('EX','Exento'),('CF','Consumidor Final'),('OTHER','Otro')]
 business_name=models.CharField('Razón social',max_length=180)
 trade_name=models.CharField('Nombre comercial',max_length=180,blank=True)
 cuit=models.CharField('CUIT',max_length=13,unique=True)
 tax_condition=models.CharField('Condición fiscal',max_length=10,choices=TAX_CONDITIONS,default='RI')
 email=models.EmailField(blank=True)
 phone=models.CharField(max_length=60,blank=True)
 address=models.CharField(max_length=220,blank=True)
 notes=models.TextField('Observaciones',blank=True,max_length=2000)
 active=models.BooleanField(default=True)
 created_at=models.DateTimeField(auto_now_add=True)
 class Meta: ordering=['business_name']
 def __str__(self): return f'{self.business_name} · {self.cuit}'


def _validated_suppliers_save(self, *args, **kwargs):
    from administration.validation import cuit
    self.cuit = cuit(self.cuit)
    if self.pk:
        from administration.models import Document
        from django.core.exceptions import ValidationError
        previous = Supplier.objects.get(pk=self.pk)
        if cuit(previous.cuit) != self.cuit and Document.objects.filter(supplier_id=self.pk).exists():
            raise ValidationError('El CUIT de una contraparte con comprobantes no se modifica.')
    self.full_clean()
    return super(Supplier, self).save(*args, **kwargs)
Supplier.save = _validated_suppliers_save


class SupplierChange(models.Model):
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name='changes')
    actor = models.ForeignKey('auth.User', on_delete=models.PROTECT)
    before = models.JSONField()
    after = models.JSONField()
    channel = models.CharField(max_length=12, choices=[('directory', 'Proveedores'), ('invoice', 'Factura')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    @property
    def changed_fields(self):
        labels = {
            'cuit': 'CUIT', 'business_name': 'Razón social', 'trade_name': 'Nombre comercial',
            'tax_condition': 'Condición fiscal', 'address': 'Domicilio', 'phone': 'Teléfono',
            'email': 'Correo', 'notes': 'Observaciones', 'active': 'Activo',
        }
        return [(label, self.before.get(field), self.after.get(field))
                for field, label in labels.items() if self.before.get(field) != self.after.get(field)]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            from django.core.exceptions import ValidationError
            raise ValidationError('El historial de proveedores no se modifica.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        raise ValidationError('El historial de proveedores no se elimina.')

