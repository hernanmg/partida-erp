from django.urls import path
from . import views

urlpatterns = [
    path("plan-cuentas/", views.account_list, name="account_list"),
    path("plan-cuentas/nueva/", views.account_create, name="account_create"),
    path("asientos/", views.journal_list, name="journal_list"),
    path("asientos/<int:pk>/", views.journal_detail, name="journal_detail"),
    path("asientos/nuevo/", views.journal_create, name="journal_create"),
    path("balance-sumas-saldos/", views.trial_balance, name="trial_balance"),
]
