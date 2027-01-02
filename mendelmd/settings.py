"""
Django settings for mendelmd project.

For more information on this file, see
https://docs.djangoproject.com/en/1.6/topics/settings/

For the full list of settings and their values, see
https://docs.djangoproject.com/en/1.6/ref/settings/
"""
import sys

# Build paths inside the project like this: os.path.join(BASE_DIR, ...)
import os
BASE_DIR = os.path.dirname(os.path.dirname(__file__))

# sys.path.insert(0, os.path.join(BASE_DIR, "apps"))

# APPS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'apps')

# sys.path.append(APPS_DIR)

# URL_PREFIX = "/rockbio"
# FORCE_SCRIPT_NAME = '/rockbio'

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/1.6/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get('SECRET_KEY', 'django-insecure-dev-only-change-in-production')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get('DJANGO_DEBUG', 'True') == 'True'


# Application definition

INSTALLED_APPS = [
    'chat',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sites',
    'django.contrib.humanize',

    #external libs
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    
    'allauth.socialaccount.providers.google',
    'crispy_forms',
    'crispy_bootstrap3',
    'django_select2',

    # 'djcelery',
    'celery',
    'django_celery_results',
    # 'kombu.transport.django',
    # 'django_celery_results',
    # 'django_celery_beat',

    #private apps

    'dashboard',
    'individuals',
    'variants',
    'diseases',
    'genes',
    'pagination',
    'cases',
    'filter_analysis',
    'pathway_analysis',
    'stats',
    'databases',
    'projects',
    'files',
    'samples',
    'upload',
    'settings',
    'tasks',
    'workers',
    'analyses',
    'formtools',
    # 'mapps',
    'django_gravatar',    
    #'storages',
    'keys',
    'servers',
    'apps',
    'djstripe',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'mendelmd.middleware.SiteAccessMiddleware',
]

ROOT_URLCONF = 'mendelmd.urls'

WSGI_APPLICATION = 'mendelmd.wsgi.application'

#DATABASES = {
#    'default': {
#        'ENGINE': 'django.db.backends.postgresql_psycopg2',
#        'NAME': 'rockbio',
#    }
#}
DATABASES = {
    'default': {
         'ENGINE': 'django.db.backends.sqlite3',
         'NAME': 'rockbio.db',
    }
}

# Internationalization
# https://docs.djangoproject.com/en/1.6/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'UTC'
# TIME_ZONE = 'America/Sao_Paulo'

USE_I18N = False

USE_L10N = False

USE_TZ = False


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/1.6/howto/static-files/

STATIC_URL = '/static/'

#STATIC_ROOT = os.path.join(BASE_DIR,'static/')

#STATIC_ROOT = '/var/www/static/'

STATICFILES_DIRS = [
    os.path.join(BASE_DIR, "static"),
]


TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [
            # insert your TEMPLATE_DIRS here
            os.path.join(BASE_DIR, "templates"),
        ],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                # Insert your TEMPLATE_CONTEXT_PROCESSORS here or use this
                # list if you haven't customized them:
                'django.contrib.auth.context_processors.auth',
                'django.template.context_processors.request',
                'django.template.context_processors.debug',
                'django.template.context_processors.i18n',
                'django.template.context_processors.media',
                'django.template.context_processors.static',
                'django.template.context_processors.tz',
                'django.contrib.messages.context_processors.messages',
                # Required by allauth template tags
                'mendelmd.context_processors.stripe',
            ],

        },
    },
]



AUTHENTICATION_BACKENDS = [
    # Needed to login by username in Django admin, regardless of `allauth`
    "django.contrib.auth.backends.ModelBackend",
    # `allauth` specific authentication methods, such as login by e-mail
    "allauth.account.auth_backends.AuthenticationBackend",
]

SITE_ID = 1

# Outgoing email. Set EMAIL_HOST (and friends) in the server's .env.email file to
# send real mail; without it messages are only printed to the log.
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
if EMAIL_HOST:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
    EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
    EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
    EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') == 'True'
    EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False') == 'True'
    EMAIL_TIMEOUT = 20
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
# The display name is quoted: an unquoted comma splits it into two addresses.
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', '"Mendel,MD" <noreply@mendelmd.org>')
SERVER_EMAIL = DEFAULT_FROM_EMAIL
# New accounts must confirm their address once real email is configured.
ACCOUNT_EMAIL_VERIFICATION = 'mandatory' if EMAIL_HOST else 'optional'

LOGIN_REDIRECT_URL = 'dashboard'

CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap3"
CRISPY_TEMPLATE_PACK = 'bootstrap3'



#this prevents crash when loading filter_analysis forms.py
# DEBUG_TOOLBAR_PATCH_SETTINGS = True

INTERNAL_IPS = ['127.0.0.1']

# new celery 4 config
CELERY_RESULT_BACKEND = 'django-db'
CELERY_CACHE_BACKEND = 'django-cache'
# CELERY_RESULT_EXTENDED = True
CELERY_IMPORTS = ('analyses.tasks','tasks.tasks','workers.tasks','individuals.tasks')

CELERYBEAT_SCHEDULE = {
    'check_queue': {
        'task': 'workers.tasks.check_queue',
        'schedule': 30.0,
    },
}

ALLOWED_HOSTS = ['localhost', '127.0.0.1']

if 'USE_DOCKER' in os.environ:
    try:
        from .local_settings_docker import *
    except ImportError:
        pass
else:
    try:
        from .local_settings import *
    except ImportError:
        pass

# CI (and anyone testing against Postgres without the docker settings) selects Postgres by env.
# Production uses local_settings_docker.py and does not set DB_ENGINE.
if os.environ.get('DB_ENGINE') == 'postgres':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'postgres'),
            'USER': os.environ.get('DB_USER', 'postgres'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': int(os.environ.get('DB_PORT', '5432')),
        }
    }

FILE_UPLOAD_PERMISSIONS = 0o0777
from datetime import timedelta

DATA_UPLOAD_MAX_NUMBER_FIELDS = 100000

# ALL AUTH
ACCOUNT_SIGNUP_FIELDS = ['email*', 'username*', 'password1*', 'password2*']
ACCOUNT_LOGIN_METHODS={"username", "email"}
ACCOUNT_SESSION_REMEMBER=True
#ACCOUNT_UNIQUE_EMAIL=True
SOCIALACCOUNT_AUTO_SIGNUP=True
SOCIALACCOUNT_QUERY_EMAIL=True

# Sign-ups are closed while per-user access controls are being completed.
# Set SIGNUP_OPEN=True in the environment to reopen.
SIGNUP_OPEN = os.environ.get('SIGNUP_OPEN', 'False') == 'True'
ACCOUNT_ADAPTER = 'mendelmd.adapters.AccountAdapter'
# Bot protection for open sign-ups: honeypot + minimum fill time form, and a
# tighter per-IP signup rate limit. nginx overwrites X-Real-IP with the real
# client address, so it is safe to trust here.
ACCOUNT_FORMS = {'signup': 'mendelmd.signup_form.ProtectedSignupForm'}
ACCOUNT_RATE_LIMITS = {'signup': '5/h/ip'}
ALLAUTH_TRUSTED_CLIENT_IP_HEADER = 'X-Real-IP'
SOCIALACCOUNT_ADAPTER = 'mendelmd.adapters.SocialAccountAdapter'

DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

# BROKER_CONNECTION_RETRY = True
# BROKER_CONNECTION_MAX_RETRIES = 0

STRIPE_TEST_PUBLIC_KEY = os.environ.get("STRIPE_TEST_PUBLIC_KEY", "")
STRIPE_TEST_SECRET_KEY = os.environ.get("STRIPE_TEST_SECRET_KEY", "")
STRIPE_LIVE_MODE = False
DJSTRIPE_WEBHOOK_SECRET = os.environ.get("DJSTRIPE_WEBHOOK_SECRET", "")

DJSTRIPE_FOREIGN_KEY_TO_FIELD = 'id'

# /chat/ AI assistant (chat app). DeepSeek chat-completions API; needs DEEPSEEK_API_KEY in the
# environment (.env.secrets); without it the chat page works but answers "not configured".
CHAT_MODEL = os.environ.get('CHAT_MODEL', 'deepseek-flash')
CHAT_MAX_TOKENS = int(os.environ.get('CHAT_MAX_TOKENS', '4096'))  # bounds reply length and time
CHAT_REASONING_EFFORT = os.environ.get('CHAT_REASONING_EFFORT', 'low')  # low | medium | high | none
CHAT_DAILY_LIMIT = int(os.environ.get('CHAT_DAILY_LIMIT', '30'))  # AI messages per user per day
CHAT_MAX_CHARS = 4000
