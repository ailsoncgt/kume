from .base import *  # noqa: F401,F403

DEBUG = False
SECRET_KEY = "test-secret-key-not-for-production"
ALLOWED_HOSTS = ["*"]

FIREBASE_AUTH_FAKE = True
STORE_FAKE_VERIFY = True
OFF_ENABLED = False
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
LEAGUE_GROUP_SIZE = 30
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Tests use a dedicated Valkey logical DB when available.
if VALKEY_HOST:  # noqa: F405
    _auth = f":{VALKEY_PASSWORD}@" if VALKEY_PASSWORD else ""  # noqa: F405
    CACHES["default"]["LOCATION"] = f"{VALKEY_SCHEME}://{_auth}{VALKEY_HOST}:{VALKEY_PORT}/15"  # noqa: F405
    CACHES["default"]["KEY_PREFIX"] = "kume_test"  # noqa: F405

MEDIA_ROOT = BASE_DIR / "test_media"  # noqa: F405

LOGGING["root"]["level"] = "WARNING"  # noqa: F405
