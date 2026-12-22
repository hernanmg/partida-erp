from django.urls import path
from ia_erp.urls import urlpatterns as validation_routes
from remote_account import enroll, verify, entry, shortcut, guide

urlpatterns = [
    path('entrar/', entry, name='remote_entry'),
    path('acceso-directo/', shortcut, name='remote_shortcut'),
    path('guia-acceso/', guide, name='remote_guide'),
    path('activar-contadora/', enroll, name='remote_enroll'),
    path('segundo-factor/', verify, name='remote_verify'),
    *validation_routes,
]
