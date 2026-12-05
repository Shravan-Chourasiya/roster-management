"""
Django settings for the config project.

Values that differ between environments (secret key, DEBUG, allowed hosts) are
read from environment variables and fall back to development-friendly defaults.

For the full list of settings and their values, see
https://docs.djangoproject.com/en/6.1/ref/settings/
"""

import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# Base directory of the project (the folder that contains manage.py).
BASE_DIR = Path(__file__).resolve().parent.parent

# Load local development variables from .env (never committed to version control).
load_dotenv(BASE_DIR / ".env")


# SECURITY WARNING: keep the secret key used in production secret!
# Set DJANGO_SECRET_KEY in the environment for any non-local deployment.
SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "django-insecure-development-only-do-not-use-in-production",
)


# SECURITY WARNING: never run with DEBUG enabled in production!
DEBUG = os.environ.get("DJANGO_DEBUG", "true").lower() in {"1", "true", "yes", "on"}


# Comma-separated list, e.g. DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost,example.com
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    # Local apps
    "core",
    "roster",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # Project-wide templates live in BASE_DIR / "templates".
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# Database
# https://docs.djangoproject.com/en/6.1/ref/settings/#databases
# The project runs on Supabase PostgreSQL through Django's built-in PostgreSQL
# backend and the psycopg (v3) driver. All connection details come from
# DATABASE_URL in the environment or .env, never from source code.

# Prefer the session pooler URI: it is reachable over IPv4, supports
# migrations and keeps long-lived connections. DATABASE_URL is a fallback.
DATABASE_URL = (
    os.environ.get("DATABASE_SESSION_POOLER")
    or os.environ.get("DATABASE_URL")
    or ""
).strip()

if not DATABASE_URL:
    raise ImproperlyConfigured(
        "No database connection string found. Set DATABASE_SESSION_POOLER "
        "(session pooler URI) in .env or the environment."
    )

_database_url = urlsplit(DATABASE_URL)

if _database_url.scheme not in {"postgres", "postgresql"}:
    raise ImproperlyConfigured(
        "DATABASE_URL must be a PostgreSQL connection string "
        "(postgresql://user:password@host:port/database)."
    )

# DB_NAME takes precedence over the database named in DATABASE_URL, so the app
# database can be created and selected without editing the connection string.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": (
            os.environ.get("DB_NAME", "").strip()
            or unquote(_database_url.path.lstrip("/"))
            or "postgres"
        ),
        "USER": unquote(_database_url.username or ""),
        "PASSWORD": unquote(_database_url.password or ""),
        "HOST": _database_url.hostname or "",
        "PORT": str(_database_url.port or 5432),
        # Supabase's session pooler allows only a small number of clients
        # (pool_size 15). The threaded dev server keeps one connection per
        # thread, so a non-zero age exhausts the pool and later requests fail
        # with ``EMAXCONNSESSION``. Closing after each request is the safe
        # default; raise this only when a larger pool is available.
        "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "0")),
        "OPTIONS": {
            "sslmode": os.environ.get("DB_SSLMODE", "require"),
            "connect_timeout": 10,
        },
    }
}

# The transaction pooler (port 6543) does not support prepared statements.
if _database_url.port == 6543:
    DATABASES["default"]["OPTIONS"]["prepare_threshold"] = None


# Password validation
# https://docs.djangoproject.com/en/6.1/ref/settings/#auth-password-validators
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/6.1/topics/i18n/
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/6.1/howto/static-files/
STATIC_URL = "static/"

# WhiteNoise configuration for serving React build and static files
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTO_REFRESH = DEBUG
WHITENOISE_MANIFEST_FILENAME = "manifest.json"

# WhiteNoise serves React build files from frontend/dist
# This is set to the project root's parent / frontend / dist
WHITENOISE_ROOT = BASE_DIR.parent / "frontend" / "dist"
WHITENOISE_INDEX_FILE = True

# Project-wide static assets are collected from BASE_DIR / "static".
STATICFILES_DIRS = [BASE_DIR / "static"]

# Destination used by `manage.py collectstatic`.
STATIC_ROOT = BASE_DIR / "staticfiles"


# Django REST Framework
# Session authentication reuses Django's existing auth tables (no new tables,
# no tokens); the React app sends the session cookie plus the CSRF token.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
}


# The Vite dev server proxies /api to Django, so the browser Origin is the
# frontend dev origin even though the request reaches Django's port.
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "CSRF_TRUSTED_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173"
    ).split(",")
    if origin.strip()
]


# Email
# https://docs.djangoproject.com/en/6.1/topics/email/#topic-email-configuration
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.console.EmailBackend",
    }
}