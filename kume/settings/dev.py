from .base import *  # noqa: F401,F403

DEBUG = env_bool("DJANGO_DEBUG", True)  # noqa: F405

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0") + ["testserver"]  # noqa: F405

CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", True)  # noqa: F405

# OAuth2 / admin over http in local dev only
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
