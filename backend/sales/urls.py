from django.urls import path
from . import views
urlpatterns=[path("clientes/",views.customer_list,name="customer_list"),path("clientes/nuevo/",views.customer_create,name="customer_create"),path("",views.invoice_list,name="sales_invoice_list"),path("nueva/",views.invoice_create,name="sales_invoice_create")]
