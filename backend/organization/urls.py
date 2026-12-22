from django.urls import path
from . import views
urlpatterns=[path("",views.structure,name="organization_structure"),path("unidad/nueva/",views.unit_create,name="business_unit_create"),path("centro-costos/nuevo/",views.cost_center_create,name="cost_center_create"),path("proyecto/nuevo/",views.project_create,name="project_create")]
