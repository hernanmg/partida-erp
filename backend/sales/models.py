from decimal import Decimal
from django.db import models
from organization.models import BusinessUnit,CostCenter,Project
class Customer(models.Model):
 business_name=models.CharField("Razón social",max_length=180); cuit=models.CharField("CUIT",max_length=13,unique=True); email=models.EmailField(blank=True); phone=models.CharField(max_length=60,blank=True); active=models.BooleanField(default=True)
 def __str__(self): return f"{self.business_name} · {self.cuit}"
class SalesInvoice(models.Model):
 STATUS=[("pending","Pendiente"),("partial","Parcial"),("paid","Cobrada")]
 customer=models.ForeignKey(Customer,on_delete=models.PROTECT,related_name="sales_invoices"); business_unit=models.ForeignKey(BusinessUnit,on_delete=models.PROTECT,related_name="sales_invoices"); cost_center=models.ForeignKey(CostCenter,on_delete=models.PROTECT,related_name="sales_invoices"); project=models.ForeignKey(Project,on_delete=models.PROTECT,null=True,blank=True,related_name="sales_invoices")
 invoice_type=models.CharField(max_length=3,default="A"); point_of_sale=models.PositiveIntegerField(); invoice_number=models.PositiveIntegerField(); issue_date=models.DateField(); due_date=models.DateField(null=True,blank=True); net_amount=models.DecimalField(max_digits=14,decimal_places=2,default=0); vat_amount=models.DecimalField(max_digits=14,decimal_places=2,default=0); other_taxes=models.DecimalField(max_digits=14,decimal_places=2,default=0); total=models.DecimalField(max_digits=14,decimal_places=2,default=0); collected_amount=models.DecimalField(max_digits=14,decimal_places=2,default=0); status=models.CharField(max_length=10,choices=STATUS,default="pending"); notes=models.TextField(blank=True)
 @property
 def balance(self): return max(self.total-self.collected_amount,Decimal("0"))
 def save(self,*a,**k):
  b=self.total-self.collected_amount; self.status="paid" if b<=0 else ("partial" if self.collected_amount>0 else "pending"); super().save(*a,**k)
 def __str__(self): return f"{self.invoice_type} {self.point_of_sale:05d}-{self.invoice_number:08d}"


def _validated_sales_save(self, *args, **kwargs):
    from administration.validation import cuit
    self.cuit = cuit(self.cuit)
    if self.pk:
        from administration.models import Document
        from django.core.exceptions import ValidationError
        previous = Customer.objects.get(pk=self.pk)
        if cuit(previous.cuit) != self.cuit and Document.objects.filter(customer_id=self.pk).exists():
            raise ValidationError('El CUIT de una contraparte con comprobantes no se modifica.')
    self.full_clean()
    return super(Customer, self).save(*args, **kwargs)
Customer.save = _validated_sales_save
