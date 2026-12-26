import os
from pathlib import Path
from urllib.parse import urlsplit

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=""):
    return os.environ.get(name) or default


CCP_ENV = env("CCP_ENV", "prod")
IS_DEV = CCP_ENV == "dev"
DEBUG = False

SECRET_KEY = env("DJANGO_SECRET_KEY")
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY")
JWT_APP_ID = env("JWT_APP_ID", "ccp")
JWT_APP_SECRET = env("JWT_APP_SECRET")
JITSI_XMPP_DOMAIN = env("JITSI_XMPP_DOMAIN", "meet.jitsi")
AGENT_AFFILIATION = env("AGENT_AFFILIATION", "owner")
for _name in ("DJANGO_SECRET_KEY", "FIELD_ENCRYPTION_KEY", "JWT_APP_SECRET"):
    if not env(_name):
        raise ImproperlyConfigured(f"{_name} is not set. Run `make env`, or see .env.example.")
if len(JWT_APP_SECRET.encode()) < 32:
    raise ImproperlyConfigured("JWT_APP_SECRET must be 32 bytes or more")

PANEL_URL = env("PANEL_URL", "http://localhost:3000").rstrip("/")
JITSI_URL = env("JITSI_URL", "https://localhost:8443").rstrip("/")
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID")
ADMIN_EMAILS = [e.strip().lower() for e in env("ADMIN_EMAILS").split(",") if e.strip()]

ALLOWED_HOSTS = [urlsplit(PANEL_URL).hostname, "panel", "localhost", "127.0.0.1"]
CSRF_TRUSTED_ORIGINS = [PANEL_URL]
_https = PANEL_URL.startswith("https://")
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = _https
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "Lax"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_CONTENT_TYPE_NOSNIFF = True

INSTALLED_APPS = [
    "daphne",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "channels",
    "rest_framework",
    "accounts",
    "agents",
    "meetings",
    "live",
    "usage",
    "budgets",
    "audit",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]
ROOT_URLCONF = "ccp_panel.urls"
ASGI_APPLICATION = "ccp_panel.asgi.application"
AUTH_USER_MODEL = "accounts.User"
APPEND_SLASH = False

# One setting picks the database. Empty means SQLite on the laptop.
DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", f"sqlite:///{env('SQLITE_PATH', str(BASE_DIR / 'db.sqlite3'))}"),
        conn_max_age=60,
        conn_health_checks=True,
    )
}
if DATABASES["default"]["ENGINE"].endswith("sqlite3"):
    DATABASES["default"]["CONN_MAX_AGE"] = 0
    DATABASES["default"]["OPTIONS"] = {
        "timeout": 20,
        "transaction_mode": "IMMEDIATE",
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
    }

REDIS_URL = env("REDIS_URL", "redis://localhost:6379/0")
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {"hosts": [REDIS_URL]},
    }
}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.auth.SessionAuth"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_THROTTLE_RATES": {"login": "10/min", "invite": "30/min", "join": "10/min"},
    # Caddy, then Next.js never sits in front of /api, so exactly one proxy is trusted.
    "NUM_PROXIES": int(env("NUM_PROXIES", "1")),
    "UNAUTHENTICATED_USER": "django.contrib.auth.models.AnonymousUser",
}

MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
MEETING_FILE_MAX_BYTES = 10 * 1024 * 1024

USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en"
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
