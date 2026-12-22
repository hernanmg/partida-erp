from pathlib import Path
from validation_env import HOST, PORT, WEB, DATABASE, DB_APP, PRIVATE, secrets_config

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = secrets_config()['django']
DEBUG = False
ALLOWED_HOSTS = [HOST]
INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'core', 'organization', 'suppliers', 'purchases', 'sales', 'accounting', 'treasury',
    'financehub', 'administration', 'mobile', 'closing',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware', 'mobile.permissions.SecurityMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware', 'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'validation_security.ValidationMiddleware',
]
ROOT_URLCONF = 'ia_erp.urls'
TEMPLATES = [{'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'], 'APP_DIRS': True, 'OPTIONS': {'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages', 'administration.presentation.navigation',
        'mobile.context.mobile_context',
    ]}}]
DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql',
    'HOST': HOST, 'PORT': str(PORT), 'NAME': DATABASE, 'USER': DB_APP,
    'PASSWORD': secrets_config()['app'], 'OPTIONS': {'hostaddr': HOST, 'connect_timeout': 5, 'sslmode': 'disable'},
    'CONN_MAX_AGE': 0}}
LANGUAGE_CODE = 'es-ar'
TIME_ZONE = 'America/Argentina/Buenos_Aires'
USE_I18N = True
USE_TZ = True
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'home_v13'
LOGOUT_REDIRECT_URL = 'login'
SESSION_COOKIE_NAME = 'iaerp_myanmar_validation_session'
CSRF_COOKIE_NAME = 'iaerp_myanmar_validation_csrf'
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Strict'
CSRF_COOKIE_SAMESITE = 'Strict'
SESSION_COOKIE_AGE = 3600
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'no-referrer'
X_FRAME_OPTIONS = 'DENY'
VALIDATION_PASSWORD_MIN_LENGTH = 10
AUTH_PASSWORD_VALIDATORS = [
    {'NAME':'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME':'django.contrib.auth.password_validation.MinimumLengthValidator','OPTIONS':{'min_length':VALIDATION_PASSWORD_MIN_LENGTH}},
    {'NAME':'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME':'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
ERP_SYNTHETIC_DEMO = False
VALIDATION_BANK_READY = False
MEDIA_ROOT = PRIVATE / 'media'
MEDIA_URL = '/private-media/'
STORAGES = {'default': {'BACKEND': 'validation_security.EncryptedStorage'},
            'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}
FILE_UPLOAD_HANDLERS = ['django.core.files.uploadhandler.MemoryFileUploadHandler']
FILE_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FILES = 1
FILE_UPLOAD_PERMISSIONS = 0o600
