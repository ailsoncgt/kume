import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env(name: str, default: str | None = None) -> str:
    return os.environ.get(name, default if default is not None else "")


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def env_float(name: str, default: float) -> float:
    value = os.environ.get(name)
    try:
        return float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


SECRET_KEY = env("DJANGO_SECRET_KEY", "insecure-dev-secret-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1") + ["testserver"]
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")

URL_PREFIX = env("DJANGO_URL_PREFIX", "").rstrip("/")
FORCE_SCRIPT_NAME = URL_PREFIX or None
USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    # domain apps
    "core",
    "accounts",
    "content",
    "profiles",
    "catalog",
    "scoring",
    "library",
    "contributions",
    "sharing",
    "notifications",
    "subscriptions",
    "family",
    "insights",
    "offline",
    "gamification",
    "ledger",
    "backoffice",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.HealthCheckHostMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "kume.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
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

WSGI_APPLICATION = "kume.wsgi.application"
ASGI_APPLICATION = "kume.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "kume"),
        "USER": env("POSTGRES_USER", "kume"),
        "PASSWORD": env("POSTGRES_PASSWORD", "kume"),
        "HOST": env("POSTGRES_HOST", "localhost"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": env_int("POSTGRES_CONN_MAX_AGE", 0),
        "CONN_HEALTH_CHECKS": env_bool("POSTGRES_CONN_HEALTH_CHECKS", True),
    }
}
POSTGRES_SSLMODE = env("POSTGRES_SSLMODE", "")
if POSTGRES_SSLMODE:
    DATABASES["default"]["OPTIONS"] = {"sslmode": POSTGRES_SSLMODE}

VALKEY_HOST = env("VALKEY_HOST", "")
VALKEY_PORT = env("VALKEY_PORT", "6379")
VALKEY_DB_CACHE = env("VALKEY_DB_CACHE", "0")
VALKEY_PASSWORD = env("VALKEY_PASSWORD", "")
VALKEY_KEY_PREFIX = env("VALKEY_KEY_PREFIX", "kume")
VALKEY_TLS = env_bool("VALKEY_TLS", False)
VALKEY_SCHEME = "valkeys" if VALKEY_TLS else "valkey"

if VALKEY_HOST:
    _valkey_auth = f":{VALKEY_PASSWORD}@" if VALKEY_PASSWORD else ""
    _valkey_location = f"{VALKEY_SCHEME}://{_valkey_auth}{VALKEY_HOST}:{VALKEY_PORT}/{VALKEY_DB_CACHE}"
    CACHES = {
        "default": {
            "BACKEND": "django_valkey.cache.ValkeyCache",
            "LOCATION": _valkey_location,
            "OPTIONS": {
                "CLIENT_CLASS": "django_valkey.client.DefaultClient",
                "SOCKET_CONNECT_TIMEOUT": 5,
                "SOCKET_TIMEOUT": 5,
            },
            "KEY_PREFIX": VALKEY_KEY_PREFIX,
            "VERSION": 1,
            "TIMEOUT": 300,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "kume-local",
        }
    }

SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
SESSION_CACHE_ALIAS = "default"

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
APPEND_SLASH = False

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "")
CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", False)
CORS_ALLOW_CREDENTIALS = False

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.authentication.FirebaseTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["accounts.permissions.IsRegisteredUser"],
    "EXCEPTION_HANDLER": "core.exceptions.api_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "core.pagination.StandardPagination",
    "PAGE_SIZE": 20,
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
        "rest_framework.parsers.FormParser",
    ],
}

# Celery
_celery_scheme = "rediss" if VALKEY_TLS else "redis"
_celery_auth = f":{VALKEY_PASSWORD}@" if VALKEY_PASSWORD else ""
_celery_host = VALKEY_HOST or "valkey"
CELERY_BROKER_URL = env("CELERY_BROKER_URL", f"{_celery_scheme}://{_celery_auth}{_celery_host}:{VALKEY_PORT}/1")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", f"{_celery_scheme}://{_celery_auth}{_celery_host}:{VALKEY_PORT}/2")
# The ElastiCache/Valkey cluster is shared by several services; every key
# produced by Kume (cache, sessions, Celery broker and results) is prefixed.
_celery_key_prefix = f"{VALKEY_KEY_PREFIX.rstrip(':')}:"
CELERY_BROKER_TRANSPORT_OPTIONS = {"global_keyprefix": _celery_key_prefix}
CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {"global_keyprefix": _celery_key_prefix}
CELERY_TIMEZONE = "UTC"
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BEAT_SCHEDULE = {
    "dispatch-outbox-every-minute": {
        "task": "core.tasks.dispatch_outbox",
        "schedule": 60.0,
    },
}

# Kume domain settings
PUBLIC_SITE_URL = env("PUBLIC_SITE_URL", "https://kume.app").rstrip("/")
HEALTH_CHECK_PATH = env("HEALTH_CHECK_PATH", "/health")
DEFAULT_PROFILE_PHOTO_MAX_SIZE_MB = env_int("PROFILE_PHOTO_MAX_SIZE_MB", 5)
SUBMISSION_PHOTO_MAX_SIZE_MB = env_int("SUBMISSION_PHOTO_MAX_SIZE_MB", 10)
UPLOAD_URL_TTL_SECONDS = env_int("UPLOAD_URL_TTL_SECONDS", 600)
AWS_SIGNED_URL_TTL_SECONDS = env_int("AWS_SIGNED_URL_TTL_SECONDS", 600)
# JSON/base64 uploads (profile photos) and raw photo PUTs need headroom; default
# Django limit (2.5 MB) is too small for 10 MB submission photos.
DATA_UPLOAD_MAX_MEMORY_SIZE = env_int(
    "DATA_UPLOAD_MAX_MEMORY_SIZE",
    max(15 * 1024 * 1024, int(SUBMISSION_PHOTO_MAX_SIZE_MB * 1.5 * 1024 * 1024)),
)

# Firebase
FIREBASE_SERVICE_ACCOUNT_JSON = env("FIREBASE_SERVICE_ACCOUNT_JSON", "")
FIREBASE_SERVICE_ACCOUNT_FILE = env("FIREBASE_SERVICE_ACCOUNT_FILE", "")
FIREBASE_CHECK_REVOKED = env_bool("FIREBASE_CHECK_REVOKED", True)
FIREBASE_VERIFY_CACHE_TTL = env_int("FIREBASE_VERIFY_CACHE_TTL", 60)
FIREBASE_AUTH_FAKE = env_bool("FIREBASE_AUTH_FAKE", False)

# Open Food Facts
OFF_ENABLED = env_bool("OFF_ENABLED", False)
OFF_API_BASE_URL = env("OFF_API_BASE_URL", "https://world.openfoodfacts.org").rstrip("/")
OFF_API_VERSION = env("OFF_API_VERSION", "v3.6")
OFF_USER_AGENT = env("OFF_USER_AGENT", "Kume/1.0 (dev@kume.app)")
OFF_TIMEOUT_SECONDS = env_int("OFF_TIMEOUT_SECONDS", 5)
OFF_RATE_LIMIT_PER_MINUTE = env_int("OFF_RATE_LIMIT_PER_MINUTE", 12)
OFF_BASIC_AUTH_USER = env("OFF_BASIC_AUTH_USER", "")
OFF_BASIC_AUTH_PASSWORD = env("OFF_BASIC_AUTH_PASSWORD", "")

# Storage
STORAGE_BACKEND = env("STORAGE_BACKEND", "filesystem")
AWS_ACCESS_KEY_ID = env("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = env("AWS_SECRET_ACCESS_KEY", "")
AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME", env("AWS_REGION", "us-east-1"))
AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME", "")
AWS_PUBLIC_BUCKET_NAME = env("AWS_PUBLIC_BUCKET_NAME", "")
AWS_PUBLIC_BASE_URL = env("AWS_PUBLIC_BASE_URL", "")
AWS_S3_ENDPOINT_URL = env("AWS_S3_ENDPOINT_URL", "")

# AI
AI_PROVIDER = env("AI_PROVIDER", "fake")
AI_API_KEY = env("AI_API_KEY", "")
AI_MODEL = env("AI_MODEL", "")
AI_TIMEOUT_SECONDS = env_int("AI_TIMEOUT_SECONDS", 60)
AI_AWS_REGION = env("AI_AWS_REGION", env("AWS_S3_REGION_NAME", "us-east-1"))
AI_MAX_TOKENS = env_int("AI_MAX_TOKENS", 1800)

# Stores
APPLE_BUNDLE_ID = env("APPLE_BUNDLE_ID", "app.kume")
APPLE_APP_APPLE_ID = env("APPLE_APP_APPLE_ID", "")
APPLE_ISSUER_ID = env("APPLE_ISSUER_ID", "")
APPLE_KEY_ID = env("APPLE_KEY_ID", "")
APPLE_PRIVATE_KEY = env("APPLE_PRIVATE_KEY", "")
APPLE_ENVIRONMENT = env("APPLE_ENVIRONMENT", "sandbox")
APPLE_ENABLED = env_bool("APPLE_ENABLED", False)
GOOGLE_PLAY_PACKAGE_NAME = env("GOOGLE_PLAY_PACKAGE_NAME", "app.kume")
GOOGLE_PLAY_SERVICE_ACCOUNT_JSON = env("GOOGLE_PLAY_SERVICE_ACCOUNT_JSON", "")
GOOGLE_PUBSUB_AUDIENCE = env("GOOGLE_PUBSUB_AUDIENCE", "")
GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL = env("GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL", "")
GOOGLE_PLAY_ENABLED = env_bool("GOOGLE_PLAY_ENABLED", False)
STORE_FAKE_VERIFY = env_bool("STORE_FAKE_VERIFY", False)

# Gamification
LEAGUE_GROUP_SIZE = env_int("LEAGUE_GROUP_SIZE", 30)
LEAGUE_PROMOTION_COUNT = env_int("LEAGUE_PROMOTION_COUNT", 3)
LEAGUE_DEMOTION_COUNT = env_int("LEAGUE_DEMOTION_COUNT", 3)

# Dev safety: fail loudly if production uses the insecure default secret.
if not DEBUG and SECRET_KEY in ("", "insecure-dev-secret-key-change-me"):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set in production")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "%(asctime)s %(levelname)s [%(name)s] %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "httpx": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
