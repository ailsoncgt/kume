from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import OutboxEvent


def enqueue(task, *args, **kwargs):
    """Run a Celery task safely.

    In eager/test mode execute inline so callers and tests see the result.
    Otherwise, only dispatch after the current DB transaction commits.
    """
    if settings.CELERY_TASK_ALWAYS_EAGER:
        return task(*args, **kwargs)
    transaction.on_commit(lambda: task.delay(*args, **kwargs))


@shared_task
def dispatch_outbox(limit: int = 100):
    """Mark pending outbox events as processed (handlers are added incrementally)."""
    events = list(OutboxEvent.objects.filter(status=OutboxEvent.STATUS_PENDING).order_by("created_at")[:limit])
    now = timezone.now()
    for event in events:
        try:
            # Domain handlers are invoked by dedicated services; the outbox keeps
            # an auditable event trail and a retry hook for future consumers.
            OutboxEvent.objects.filter(pk=event.pk).update(
                status=OutboxEvent.STATUS_PROCESSED,
                processed_at=now,
                attempts=event.attempts + 1,
                last_error="",
            )
        except Exception as exc:  # pragma: no cover - defensive
            OutboxEvent.objects.filter(pk=event.pk).update(
                status=OutboxEvent.STATUS_FAILED,
                attempts=event.attempts + 1,
                last_error=str(exc)[:2000],
            )
    return {"processed": len(events)}
