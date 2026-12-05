"""
Vercel serverless function that serves the Django application.
This file is invoked by Vercel's @vercel/python builder.
"""

import os
import sys
from pathlib import Path

# Add the project root to the Python path
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

# Set the Django settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Set environment variables for production
# These should ideally come from Vercel environment variables
debug_val = os.environ.get("DJANGO_DEBUG", "false")
if debug_val and str(debug_val).lower() in {"1", "true", "yes"}:
    os.environ["DJANGO_DEBUG"] = "True"
else:
    os.environ["DJANGO_DEBUG"] = "False"

allowed_hosts = os.environ.get("DJANGO_ALLOWED_HOSTS", "")
if allowed_hosts:
    os.environ["ALLOWED_HOSTS"] = allowed_hosts
else:
    os.environ["ALLOWED_HOSTS"] = "127.0.0.1,localhost"

# Database configuration from environment
db_url = os.environ.get("DATABASE_SESSION_POOLER", "")
if db_url:
    os.environ["DATABASE_URL"] = db_url

# SSL mode
sslmode = os.environ.get("DB_SSLMODE", "require")
if sslmode:
    os.environ["DB_SSLMODE"] = sslmode

# Connection age
conn_max_age = os.environ.get("DB_CONN_MAX_AGE", "0")
os.environ["CONN_MAX_AGE"] = conn_max_age

# Secret key
secret_key = os.environ.get("DJANGO_SECRET_KEY", "")
if secret_key:
    os.environ["SECRET_KEY"] = secret_key

# CSRF trusted origins
csrf_origins = os.environ.get("CSRF_TRUSTED_ORIGINS", "")
if csrf_origins:
    os.environ["CSRF_TRUSTED_ORIGINS"] = csrf_origins

# Activate Django
from django.core.wsgi import get_wsgi_application

application = get_wsgi_application()