from django.urls import path
from . import views
urlpatterns=[path('facturas-recibidas/',views.inbox_list,name='invoice_inbox_list'),path('facturas-recibidas/nueva/',views.inbox_create,name='invoice_inbox_create'),path('facturas-recibidas/<int:pk>/',views.inbox_review,name='invoice_inbox_review'),path('pagos/',views.payment_list,name='supplier_payment_list'),path('pagos/nuevo/',views.payment_create,name='supplier_payment_create')]
