"""HTTPS settings exclusively for the approved validation gateway."""
from .settings import *
import hashlib
import hmac
from remote_validation import config

host, _, _ = config()
ALLOWED_HOSTS = [host]
SECRET_KEY = hmac.new(SECRET_KEY.encode(), b'myanmar-validation-https', hashlib.sha256).hexdigest()
SESSION_COOKIE_NAME = '__Host-iaerp_myanmar_remote'
CSRF_COOKIE_NAME = '__Host-iaerp_myanmar_remote_csrf'
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
CSRF_TRUSTED_ORIGINS = ['https://' + host]
MIDDLEWARE = MIDDLEWARE + ['remote_account.RemoteAccountMiddleware']

ROOT_URLCONF = 'ia_erp.urls_remote_validation'
SECURE_HSTS_SECONDS = 31536000
