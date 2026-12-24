from django.db import connection
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthCheckView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        checks = {"database": "ok", "cache": "ok"}
        healthy = True
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception as exc:  # pragma: no cover - depends on infra failure
            checks["database"] = f"error: {type(exc).__name__}"
            healthy = False
        try:
            from django.core.cache import cache

            cache.set("healthcheck", "ok", timeout=5)
            if cache.get("healthcheck") != "ok":
                raise RuntimeError("cache read mismatch")
        except Exception as exc:  # pragma: no cover - depends on infra failure
            checks["cache"] = f"error: {type(exc).__name__}"
            healthy = False
        return Response(
            {"status": "healthy" if healthy else "degraded", "checks": checks},
            status=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        )


def server_error(request):
    from django.http import JsonResponse

    return JsonResponse({"code": "INTERNAL_ERROR", "detail": "Erro interno do servidor."}, status=500)


def not_found_handler(request, exception=None):
    from django.http import JsonResponse

    return JsonResponse({"code": "NOT_FOUND", "detail": "Recurso não encontrado."}, status=404)
