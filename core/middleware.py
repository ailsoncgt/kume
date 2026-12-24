from __future__ import annotations

from django.conf import settings


class HealthCheckHostMiddleware:
    """Allow ALB health checks that use the target's internal IP as Host header.

    The public API keeps strict ALLOWED_HOSTS validation. Only the configured
    health check path is rewritten to a known allowed host before Django's
    CommonMiddleware validates the request.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        health_path = getattr(settings, "HEALTH_CHECK_PATH", "/health")
        if request.path == health_path:
            allowed_hosts = [
                host.strip().lstrip(".").lstrip("*.")
                for host in getattr(settings, "ALLOWED_HOSTS", [])
                if host and host not in ("*", ".*")
            ]
            if allowed_hosts:
                request.META["HTTP_HOST"] = allowed_hosts[0]
        return self.get_response(request)
