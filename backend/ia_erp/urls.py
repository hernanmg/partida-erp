from django.urls import include, path
from django.contrib.auth.views import LogoutView
from administration.urls import urlpatterns as administration_routes

urlpatterns = [
    path('', include('organization.unit_urls')),
    path('', include('closing.urls')),
    path('', include('mobile.urls')),
    path('accounts/logout/', LogoutView.as_view(), name='logout'),
]
urlpatterns += [route for route in administration_routes
                if route.name not in {'demo_access', 'local_health'}]
