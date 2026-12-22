from django.urls import path,include
from administration.urls import urlpatterns as administrative
from .auth import sign_in,sign_out
urlpatterns=[path('',include('closing.urls')),path('accounts/login/',sign_in,name='login'),path('accounts/logout/',sign_out,name='logout'),path('',include('mobile.urls'))]
urlpatterns += [route for route in administrative if route.name not in ('demo_access','local_health')]
