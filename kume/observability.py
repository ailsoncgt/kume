"""Optional observability integrations (Sentry)."""

from __future__ import annotations


def init_sentry(
    dsn: str,
    *,
    environment: str = "production",
    release: str | None = None,
    traces_sample_rate: float = 0.0,
) -> bool:
    """Initialize Sentry for Django and Celery when a DSN is configured."""
    if not dsn:
        return False

    import logging

    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.django import DjangoIntegration

    try:
        rate = float(traces_sample_rate or 0.0)
    except (TypeError, ValueError):
        rate = 0.0
    try:
        sentry_sdk.init(
            dsn=dsn,
            environment=environment or "production",
            release=release or None,
            traces_sample_rate=max(0.0, min(1.0, rate)),
            # sentry-sdk 3.x removed send_default_pii; keep PII/body/query
            # collection restricted to the equivalent safe baseline.
            data_collection={
                "user_info": False,
                "http_bodies": [],
                "graphql": {"document": False, "variables": False},
                "gen_ai": {"inputs": False, "outputs": False},
                "mcp": {"inputs": False, "outputs": False},
                "database_query_data": False,
                "queues": False,
                "stack_frame_variables": {"mode": "denylist"},
                "http_headers": {
                    "request": {
                        "mode": "denylist",
                        "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
                    },
                },
                "cookies": {
                    "mode": "denylist",
                    "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
                },
                "url_query_params": {
                    "mode": "denylist",
                    "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
                },
            },
            integrations=[DjangoIntegration(), CeleryIntegration()],
        )
    except Exception:
        # Sentry is optional observability and must never block API boot.
        logging.getLogger(__name__).exception("Failed to initialize Sentry")
        return False
    return True
