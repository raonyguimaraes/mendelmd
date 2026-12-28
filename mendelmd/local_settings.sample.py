#!/usr/bin/env python
# -*- coding: utf-8 -*-
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql_psycopg2',
        'NAME': 'rockbio',
    }
}

SECRET_KEY = 'change-me'  # generate: python3 -c "import secrets; print(secrets.token_urlsafe(50))"
DEBUG = True
#EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
#EMAIL_HOST = 'smtp.gmail.com'
#EMAIL_HOST_USER = ''
#EMAIL_HOST_PASSWORD = ''
#EMAIL_PORT = 587
#EMAIL_USE_TLS = True
import os
BASE_DIR = os.path.dirname(os.path.dirname(__file__))
STATICFILES_DIRS = (
    os.path.join(BASE_DIR, "static"),
   '/var/www/html/static/',
)

# STATIC_URL = '/var/www/static/'
# STATICFILES_DIRS =[
#     os.path.join(BASE_DIR, "static"),
# ]
