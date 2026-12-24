"""Gunicorn logger that skips access-log lines for health checks."""

from __future__ import annotations

import os

from gunicorn.glogging import Logger


def _health_check_path() -> str:
    raw = os.environ.get("HEALTH_CHECK_PATH", "/health").strip() or "/health"
    if len(raw) > 1:
        raw = raw.rstrip("/")
    return raw


def should_skip_access_log(environ) -> bool:
    """Return True for requests to the configured health-check path."""
    health_path = _health_check_path()
    if health_path == "/":
        return False
    path = str((environ or {}).get("PATH_INFO", "") or "").rstrip("/") or "/"
    return path == health_path


class KumeLogger(Logger):
    """Suppress noisy ALB/Docker health-check lines from gunicorn access logs."""

    def access(self, resp, req, environ, request_time):
        if should_skip_access_log(environ):
            return
        super().access(resp, req, environ, request_time)
