from django.urls import path
from . import unit_views as v
urlpatterns = [
    path('configuracion/unidades/', v.units, name='business_units'),
    path('configuracion/unidades/nueva/', v.edit, name='business_unit_create'),
    path('configuracion/unidades/<int:pk>/', v.edit, name='business_unit_edit'),
    path('configuracion/unidades/<int:pk>/estado/', v.status, name='business_unit_status'),
]
