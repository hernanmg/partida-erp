from django.urls import path
from . import views
urlpatterns=[path('',views.invoice_list,name='purchase_list'),path('nueva/',views.invoice_create,name='purchase_create')]
