from django.contrib import admin
from .models import IncomingInvoice,SupplierPayment,CustomerCollection,ManagementAlert
admin.site.register(IncomingInvoice); admin.site.register(SupplierPayment); admin.site.register(CustomerCollection); admin.site.register(ManagementAlert)
