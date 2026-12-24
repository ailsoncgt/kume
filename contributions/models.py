from django.conf import settings
from django.db import models

from core.models import BaseModel


class ProductRequest(BaseModel):
    STATUS_QUEUED = "queued"
    STATUS_IN_REVIEW = "in_review"
    STATUS_FULFILLED = "fulfilled"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = [
        (STATUS_QUEUED, "Queued"),
        (STATUS_IN_REVIEW, "In review"),
        (STATUS_FULFILLED, "Fulfilled"),
        (STATUS_REJECTED, "Rejected"),
    ]

    barcode = models.CharField(max_length=20, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_QUEUED, db_index=True)
    demand_count = models.PositiveIntegerField(default=0)
    fulfilled_product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="fulfilled_requests"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Request {self.barcode} ({self.status}, demand={self.demand_count})"


class RequestSubscription(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="request_subscriptions")
    request = models.ForeignKey(ProductRequest, on_delete=models.CASCADE, related_name="subscriptions")
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "request"], name="uniq_request_subscription")]


class UploadTicket(BaseModel):
    KIND_FRONT = "front"
    KIND_INGREDIENTS = "ingredients"
    KIND_CHOICES = [(KIND_FRONT, "Front"), (KIND_INGREDIENTS, "Ingredients")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="upload_tickets")
    barcode = models.CharField(max_length=20)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    content_type = models.CharField(max_length=80, default="image/jpeg")
    object_key = models.CharField(max_length=300, unique=True)
    expires_at = models.DateTimeField()
    uploaded_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Submission(BaseModel):
    STATUS_PROCESSING = "processing"
    STATUS_IN_REVIEW = "in_review"
    STATUS_ESCALATED = "escalated"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = [
        (STATUS_PROCESSING, "Processing"),
        (STATUS_IN_REVIEW, "In review"),
        (STATUS_ESCALATED, "Escalated"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="submissions")
    barcode = models.CharField(max_length=20, db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PROCESSING, db_index=True)
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="submissions"
    )
    extracted_data = models.JSONField(default=dict, blank=True)
    decision = models.CharField(max_length=40, blank=True)
    rejection_reason = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_submissions"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"Submission {self.id} {self.barcode} ({self.status})"


class SubmissionPhoto(BaseModel):
    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="photos")
    kind = models.CharField(max_length=20, choices=UploadTicket.KIND_CHOICES)
    object_key = models.CharField(max_length=300)
    content_type = models.CharField(max_length=80, blank=True, default="")
    size = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["created_at"]


class SubmissionExtraction(BaseModel):
    submission = models.OneToOneField(Submission, on_delete=models.CASCADE, related_name="extraction")
    provider = models.CharField(max_length=50, blank=True)
    model = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, default="completed")
    parsed_data = models.JSONField(default=dict, blank=True)
    confidence = models.JSONField(default=dict, blank=True)
    raw_response = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    cost_estimate = models.DecimalField(max_digits=8, decimal_places=4, default=0)


class ProductCorrection(BaseModel):
    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_ESCALATED = "escalated"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_REJECTED, "Rejected"),
        (STATUS_ESCALATED, "Escalated"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="corrections")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="corrections")
    fields = models.JSONField(default=dict)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_corrections"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]


class ReviewAction(BaseModel):
    DECISION_CONFIRM = "confirm"
    DECISION_CORRECT = "correct"
    DECISION_REJECT = "reject"
    DECISION_APPROVE = "approve"
    DECISION_CHOICES = [
        (DECISION_CONFIRM, "Confirm"),
        (DECISION_CORRECT, "Correct"),
        (DECISION_REJECT, "Reject"),
        (DECISION_APPROVE, "Approve"),
    ]

    submission = models.ForeignKey(Submission, null=True, blank=True, on_delete=models.CASCADE, related_name="reviews")
    correction = models.ForeignKey(
        ProductCorrection, null=True, blank=True, on_delete=models.CASCADE, related_name="reviews"
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="review_actions"
    )
    decision = models.CharField(max_length=20, choices=DECISION_CHOICES)
    corrections = models.JSONField(default=dict, blank=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
