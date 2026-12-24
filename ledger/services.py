from __future__ import annotations

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from ledger.models import LedgerEntry, PointAccount


def get_balance(user) -> int:
    account = PointAccount.objects.filter(user=user).only("balance").first()
    return account.balance if account else 0


def _apply_entry_to_account(entry: LedgerEntry) -> None:
    account, _ = PointAccount.objects.select_for_update().get_or_create(user_id=entry.user_id)
    if entry.kind == LedgerEntry.KIND_CREDIT:
        account.balance += entry.amount
        account.lifetime_approved += entry.amount
    else:
        account.balance = max(0, account.balance - entry.amount)
    account.save(update_fields=["balance", "lifetime_approved", "updated_at"])


def approve_entry(entry: LedgerEntry) -> LedgerEntry:
    with transaction.atomic():
        locked = LedgerEntry.objects.select_for_update().get(pk=entry.pk)
        if locked.status == LedgerEntry.STATUS_APPROVED:
            return locked
        if locked.status == LedgerEntry.STATUS_REJECTED:
            return locked
        locked.status = LedgerEntry.STATUS_APPROVED
        locked.approved_at = timezone.now()
        locked.save(update_fields=["status", "approved_at", "updated_at"])
        _apply_entry_to_account(locked)
        return locked


def reject_entry(entry: LedgerEntry) -> LedgerEntry:
    with transaction.atomic():
        locked = LedgerEntry.objects.select_for_update().get(pk=entry.pk)
        if locked.status == LedgerEntry.STATUS_REJECTED:
            return locked
        if locked.status == LedgerEntry.STATUS_APPROVED:
            return locked
        locked.status = LedgerEntry.STATUS_REJECTED
        locked.rejected_at = timezone.now()
        locked.save(update_fields=["status", "rejected_at", "updated_at"])
        return locked


def award_points(
    user,
    amount: int,
    *,
    source: str,
    idempotency_key: str,
    reference_type: str = "",
    reference_id: str = "",
    description: str = "",
    status: str = LedgerEntry.STATUS_APPROVED,
    metadata: dict | None = None,
    created_by=None,
) -> LedgerEntry:
    amount = int(amount)
    if amount <= 0:
        raise ValueError("amount deve ser positivo.")
    with transaction.atomic():
        entry, created = LedgerEntry.objects.get_or_create(
            idempotency_key=idempotency_key,
            defaults={
                "user": user,
                "amount": amount,
                "kind": LedgerEntry.KIND_CREDIT,
                "source": source,
                "status": LedgerEntry.STATUS_PENDING,
                "reference_type": reference_type[:50],
                "reference_id": str(reference_id)[:64],
                "description": description[:255],
                "metadata": metadata or {},
                "created_by": created_by if getattr(created_by, "is_authenticated", False) else None,
            },
        )
        if created and status == LedgerEntry.STATUS_APPROVED:
            entry = approve_entry(entry)
        elif not created and status == LedgerEntry.STATUS_APPROVED and entry.status == LedgerEntry.STATUS_PENDING:
            entry = approve_entry(entry)
        return entry


def history_queryset(user):
    return LedgerEntry.objects.filter(user=user, status=LedgerEntry.STATUS_APPROVED).order_by("-approved_at", "-created_at")


def approved_points_between(user, start, end) -> int:
    total = (
        LedgerEntry.objects.filter(
            user=user,
            status=LedgerEntry.STATUS_APPROVED,
            kind=LedgerEntry.KIND_CREDIT,
            approved_at__gte=start,
            approved_at__lt=end,
        ).aggregate(total=Sum("amount"))["total"]
        or 0
    )
    return int(total)


def serialize_entry(entry: LedgerEntry) -> dict:
    return {
        "id": str(entry.id),
        "amount": entry.amount,
        "kind": entry.kind,
        "source": entry.source,
        "description": entry.description,
        "reference_type": entry.reference_type,
        "reference_id": entry.reference_id,
        "created_at": entry.created_at,
        "approved_at": entry.approved_at,
    }
