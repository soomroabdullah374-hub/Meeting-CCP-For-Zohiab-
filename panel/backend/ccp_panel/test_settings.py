import os

os.environ.update(
    CCP_ENV="dev",
    DJANGO_SECRET_KEY="test-only-secret-key-that-is-long-enough-000",
    FIELD_ENCRYPTION_KEY="MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE=",
    JWT_APP_SECRET="test-only-jwt-secret-0123456789abcdef",
    ADMIN_EMAILS="admin@example.com",
    PANEL_URL="https://panel.test",
    JITSI_URL="https://meet.test",
    LLM_MODEL="",
)

from .settings import *  # noqa: E402, F403

ALLOWED_HOSTS = ["*"]
if not os.environ.get("TEST_DATABASE_URL"):
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
else:
    import dj_database_url

    DATABASES = {"default": dj_database_url.parse(os.environ["TEST_DATABASE_URL"])}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
