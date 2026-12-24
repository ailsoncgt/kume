from core.exceptions import DomainError
from core.models import AuditLog, OutboxEvent


def emit_event(event_type: str, payload: dict, *, aggregate_type: str = "", aggregate_id: str = "") -> OutboxEvent:
    return OutboxEvent.objects.create(
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=str(aggregate_id),
        payload=payload,
    )


def log_audit(actor, action: str, target_type: str, target_id, *, before: dict | None = None, after: dict | None = None, metadata: dict | None = None) -> AuditLog:
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        before=before or {},
        after=after or {},
        metadata=metadata or {},
    )


def require_fields(data, fields: list[str]) -> None:
    missing = [field for field in fields if data.get(field) in (None, "")]
    if missing:
        raise DomainError(
            "Campos obrigatórios ausentes.",
            code="VALIDATION_ERROR",
            status_code=400,
            extras={"errors": {field: ["Este campo é obrigatório."] for field in missing}},
        )
