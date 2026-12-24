from kume.observability import init_sentry

from .base import *  # noqa: F401,F403

DEBUG = env_bool("DJANGO_DEBUG", False)  # noqa: F405

if SECRET_KEY in ("", "insecure-dev-secret-key-change-me"):  # noqa: F405
    raise ImproperlyConfigured("DJANGO_SECRET_KEY is required in production")  # noqa: F405

# Behind ALB, HTTP->HTTPS redirect is handled by the load balancer and the
# health check reaches the container over HTTP. Enable only for direct TLS.
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", False)  # noqa: F405
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", 31536000)  # noqa: F405
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", True)  # noqa: F405
# Do not opt into browser HSTS preload by default; enable only after every
# subdomain is permanently HTTPS.
SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD", False)  # noqa: F405
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
ALLOWED_HOSTS = [host for host in ALLOWED_HOSTS if host != "testserver"]  # noqa: F405

# WhiteNoise serves collected static files with compressed manifest hashes.
STORAGES["staticfiles"]["BACKEND"] = "whitenoise.storage.CompressedManifestStaticFilesStorage"  # noqa: F405

# Reuse DB connections; health checks discard broken connections after failover.
DATABASES["default"]["CONN_MAX_AGE"] = env_int("POSTGRES_CONN_MAX_AGE", 60)  # noqa: F405
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True  # noqa: F405

if str(STORAGE_BACKEND).strip().lower() == "s3":  # noqa: F405
    if not AWS_STORAGE_BUCKET_NAME:  # noqa: F405
        raise ImproperlyConfigured("AWS_STORAGE_BUCKET_NAME is required when STORAGE_BACKEND=s3")  # noqa: F405
    if not AWS_PUBLIC_BUCKET_NAME:  # noqa: F405
        raise ImproperlyConfigured("AWS_PUBLIC_BUCKET_NAME is required when STORAGE_BACKEND=s3")  # noqa: F405
    if AWS_PUBLIC_BUCKET_NAME == AWS_STORAGE_BUCKET_NAME:  # noqa: F405
        raise ImproperlyConfigured(  # noqa: F405
            "AWS_PUBLIC_BUCKET_NAME must be a separate bucket from AWS_STORAGE_BUCKET_NAME"
        )

if FIREBASE_AUTH_FAKE:  # noqa: F405
    raise ImproperlyConfigured("FIREBASE_AUTH_FAKE must be disabled in production")  # noqa: F405
if STORE_FAKE_VERIFY:  # noqa: F405
    raise ImproperlyConfigured("STORE_FAKE_VERIFY must be disabled in production")  # noqa: F405

# Sentry (Django + Celery). DSN is optional; leave empty to disable.
SENTRY_DSN = env("SENTRY_DSN", "")  # noqa: F405
SENTRY_ENVIRONMENT = env("SENTRY_ENVIRONMENT", "production")  # noqa: F405
SENTRY_RELEASE = env("SENTRY_RELEASE", "")  # noqa: F405
SENTRY_TRACES_SAMPLE_RATE = env_float("SENTRY_TRACES_SAMPLE_RATE", 0.0)  # noqa: F405

init_sentry(
    SENTRY_DSN,
    environment=SENTRY_ENVIRONMENT,
    release=SENTRY_RELEASE or None,
    traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
)
