from django.conf import settings
from django.db import models

from core.models import BaseModel


class PointAccount(BaseModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="point_account")
    balance = models.PositiveIntegerField(default=0)
    lifetime_approved = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.user_id}: {self.balance} pts"


class LedgerEntry(BaseModel):
    KIND_CREDIT = "credit"
    KIND_DEBIT = "debit"
    KIND_CHOICES = [(KIND_CREDIT, "Credit"), (KIND_DEBIT, "Debit")]

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
    ]

    SOURCE_SUBMISSION_APPROVED = "submission_approved"
    SOURCE_REVIEW = "review"
    SOURCE_CORRECTION_APPROVED = "correction_approved"
    SOURCE_ADJUSTMENT = "adjustment"
    SOURCE_BADGE = "badge"
    SOURCE_LEAGUE_REWARD = "league_reward"
    SOURCE_SIGNUP = "signup"
    SOURCE_CHOICES = [
        (SOURCE_SUBMISSION_APPROVED, "Submission approved"),
        (SOURCE_REVIEW, "Review decision"),
        (SOURCE_CORRECTION_APPROVED, "Correction approved"),
        (SOURCE_ADJUSTMENT, "Adjustment"),
        (SOURCE_BADGE, "Badge"),
        (SOURCE_LEAGUE_REWARD, "League reward"),
        (SOURCE_SIGNUP, "Signup"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ledger_entries")
    amount = models.PositiveIntegerField()
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_CREDIT)
    source = models.CharField(max_length=50, choices=SOURCE_CHOICES, default=SOURCE_ADJUSTMENT)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    reference_type = models.CharField(max_length=50, blank=True)
    reference_id = models.CharField(max_length=64, blank=True)
    idempotency_key = models.CharField(max_length=150, unique=True)
    description = models.CharField(max_length=255, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_ledger_entries",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "status", "-created_at"]),
            models.Index(fields=["user", "status", "-approved_at"]),
        ]

    def __str__(self):
        return f"{self.user_id} {self.kind} {self.amount} ({self.source}/{self.status})"
