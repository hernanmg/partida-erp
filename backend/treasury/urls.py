from django.urls import path
from . import views

urlpatterns = [
    path("cuentas/", views.account_list, name="financial_account_list"),
    path("cuentas/nueva/", views.account_create, name="financial_account_create"),
    path("movimientos/", views.movement_list, name="treasury_movement_list"),
    path("movimientos/nuevo/", views.movement_create, name="treasury_movement_create"),
]
