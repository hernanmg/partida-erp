from django.urls import path
from . import views,pwa,share
from .auth import ProtectedLoginView
urlpatterns=[path('inicio/',views.home,name='home_v13'),path('mi-acceso/',views.profile,name='profile_v13'),
 path('accounts/login/',ProtectedLoginView.as_view(),name='login'),
 path('revision/',views.inbox,name='inbox_list_v1'),path('recepcion/nueva/',views.receive,name='receive_v13'),
 path('revision/nueva/',views.legacy_receive,name='inbox_create'),path('revision/pdf/<int:pk>/',views.source,name='inbox_file'),path('revision/<int:inbox_id>/',views.review,name='inbox_review_v1'),
 path('mobile/estado/',views.online,name='online_v13'),path('manifest.webmanifest',pwa.manifest,name='pwa_manifest'),path('sw.js',pwa.worker,name='pwa_worker'),path('sin-conexion/',pwa.offline,name='pwa_offline'),path('instalar/',pwa.install,name='pwa_install'),
 path('mobile/compartir/',share.target,name='share_target'),path('mobile/compartir/<str:token>/',share.confirm,name='share_confirm')]
