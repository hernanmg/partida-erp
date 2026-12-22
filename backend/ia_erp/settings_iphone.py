"""Dormant HTTPS profile for the same isolated 1.2 data. Never use runserver to publish it."""
from .settings import *
from iphone_access.config import host_name
import hashlib
IPHONE_HOST=host_name(os.environ.get('ERP_IPHONE_HOST',''))
DEBUG=False
ALLOWED_HOSTS=[IPHONE_HOST]
CSRF_TRUSTED_ORIGINS=['https://'+IPHONE_HOST]
ROOT_URLCONF='iphone_access.urls'
AUTHENTICATION_BACKENDS=['iphone_access.auth.ApprovedIdentityBackend']
MIDDLEWARE=list(MIDDLEWARE) # Importing this profile must not modify the laptop's settings module.
MIDDLEWARE.insert(MIDDLEWARE.index('django.contrib.auth.middleware.AuthenticationMiddleware')+1,'iphone_access.auth.IdentitySessionMiddleware')
SESSION_COOKIE_NAME='__Host-iaerp_iphone_session'
CSRF_COOKIE_NAME='__Host-iaerp_iphone_csrf'
SESSION_COOKIE_SECURE=True
CSRF_COOKIE_SECURE=True
SESSION_COOKIE_PATH='/'
CSRF_COOKIE_PATH='/'
SESSION_COOKIE_DOMAIN=None
CSRF_COOKIE_DOMAIN=None
SESSION_COOKIE_AGE=2*60*60
SESSION_SAVE_EVERY_REQUEST=False
SECURE_SSL_REDIRECT=True
SECURE_HSTS_SECONDS=3600 # Short trial policy, exact host only.
SECURE_HSTS_INCLUDE_SUBDOMAINS=False
SECURE_HSTS_PRELOAD=False
SECURE_PROXY_SSL_HEADER=None # The gated WSGI adapter sets HTTPS; arbitrary forwarded headers are ignored.
SECRET_KEY=hashlib.sha256((SECRET_KEY+'|iphone-private-v1').encode()).hexdigest()
LOGIN_URL='login'
LOGIN_REDIRECT_URL='home_v13'
LOGOUT_REDIRECT_URL='login'
