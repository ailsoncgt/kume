import logging

from rest_framework import status
from rest_framework.exceptions import (
    APIException,
    AuthenticationFailed,
    MethodNotAllowed,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.response import Response

logger = logging.getLogger(__name__)


class DomainError(APIException):
    """Domain-level API error carrying the Kume error envelope."""

    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "ERROR"

    def __init__(self, detail, *, code: str | None = None, status_code: int | None = None, extras: dict | None = None):
        self.code = code or self.default_code
        if status_code is not None:
            self.status_code = status_code
        self.extras = dict(extras or {})
        super().__init__(detail, code=self.code)


def unauthenticated(detail: str = "Token ausente, inválido ou expirado.") -> DomainError:
    return DomainError(detail, code="UNAUTHENTICATED", status_code=status.HTTP_401_UNAUTHORIZED)


def validation_error(detail: str = "Dados inválidos.", errors: dict | None = None) -> DomainError:
    return DomainError(detail, code="VALIDATION_ERROR", status_code=status.HTTP_400_BAD_REQUEST, extras={"errors": errors} if errors else None)


def not_found(code: str = "NOT_FOUND", detail: str = "Recurso não encontrado.", extras: dict | None = None) -> DomainError:
    return DomainError(detail, code=code, status_code=status.HTTP_404_NOT_FOUND, extras=extras)


def product_not_found(queue_status: str = "none") -> DomainError:
    return DomainError(
        "Produto ainda não cadastrado.",
        code="PRODUCT_NOT_FOUND",
        status_code=status.HTTP_404_NOT_FOUND,
        extras={"queue_status": queue_status},
    )


def user_not_found() -> DomainError:
    return DomainError("Conta Kume ainda não existe.", code="USER_NOT_FOUND", status_code=status.HTTP_404_NOT_FOUND)


def premium_required() -> DomainError:
    return DomainError("Recurso exclusivo do Kume Premium.", code="PREMIUM_REQUIRED", status_code=status.HTTP_403_FORBIDDEN)


def level_required(detail: str = "Nível insuficiente para esta ação.") -> DomainError:
    return DomainError(detail, code="LEVEL_REQUIRED", status_code=status.HTTP_403_FORBIDDEN)


def staff_required() -> DomainError:
    return DomainError("Acesso restrito à equipe.", code="STAFF_REQUIRED", status_code=status.HTTP_403_FORBIDDEN)


def conflict(detail: str = "Conflito de estado.") -> DomainError:
    return DomainError(detail, code="CONFLICT", status_code=status.HTTP_409_CONFLICT)


def service_unavailable(detail: str = "Serviço externo indisponível.") -> DomainError:
    return DomainError(detail, code="SERVICE_UNAVAILABLE", status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def _first_error(value):
    if isinstance(value, dict):
        for item in value.values():
            return _first_error(item)
    if isinstance(value, list) and value:
        return _first_error(value[0])
    return str(value)


def api_exception_handler(exc, context):
    headers = {}
    if isinstance(exc, DomainError):
        body = {"code": exc.code, "detail": str(exc.detail)}
        body.update(exc.extras)
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            headers["WWW-Authenticate"] = "Bearer"
        return Response(body, status=exc.status_code, headers=headers)

    if isinstance(exc, ValidationError):
        return Response(
            {"code": "VALIDATION_ERROR", "detail": "Dados inválidos.", "errors": exc.detail},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if isinstance(exc, (NotAuthenticated, AuthenticationFailed)):
        detail = exc.detail if isinstance(exc.detail, str) else "Token ausente, inválido ou expirado."
        return Response(
            {"code": "UNAUTHENTICATED", "detail": detail},
            status=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": "Bearer"},
        )

    if isinstance(exc, PermissionDenied):
        detail = exc.detail if isinstance(exc.detail, str) else "Permissão negada."
        return Response({"code": "FORBIDDEN", "detail": detail}, status=status.HTTP_403_FORBIDDEN)

    if isinstance(exc, NotFound):
        return Response({"code": "NOT_FOUND", "detail": "Recurso não encontrado."}, status=status.HTTP_404_NOT_FOUND)

    if isinstance(exc, MethodNotAllowed):
        return Response(
            {"code": "METHOD_NOT_ALLOWED", "detail": "Método não permitido."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    if isinstance(exc, Throttled):
        wait = int(exc.wait or 0) if getattr(exc, "wait", None) is not None else None
        if wait is not None:
            headers["Retry-After"] = str(wait)
        return Response(
            {"code": "RATE_LIMITED", "detail": "Muitas requisições. Tente novamente em instantes."},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
            headers=headers,
        )

    if isinstance(exc, APIException):
        code = exc.get_codes() if isinstance(exc.get_codes(), str) else "ERROR"
        return Response(
            {"code": str(code).upper(), "detail": str(exc.detail)},
            status=exc.status_code,
        )

    logger.exception("Unhandled server error", exc_info=exc)
    return None
