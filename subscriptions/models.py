from django.conf import settings
from django.db import models

from core.models import BaseModel

ENTITLEMENT_KEYS = ("family", "insights", "offline", "advanced_filters")
ACTIVE_SUBSCRIPTION_STATUSES = ("active", "grace", "billing_retry")


class Plan(BaseModel):
    PERIOD_MONTHLY = "monthly"
    PERIOD_YEARLY = "yearly"
    PERIOD_CHOICES = [(PERIOD_MONTHLY, "Monthly"), (PERIOD_YEARLY, "Yearly")]

    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    currency = models.CharField(max_length=3, default="BRL")
    period = models.CharField(max_length=10, choices=PERIOD_CHOICES, default=PERIOD_MONTHLY)
    entitlements = models.JSONField(default=list, blank=True)
    family_seats = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "price"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class StoreProduct(BaseModel):
    PROVIDER_APP_STORE = "app_store"
    PROVIDER_GOOGLE_PLAY = "google_play"
    PROVIDER_CHOICES = [(PROVIDER_APP_STORE, "App Store"), (PROVIDER_GOOGLE_PLAY, "Google Play")]

    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="store_products")
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    product_id = models.CharField(max_length=120)
    base_plan_id = models.CharField(max_length=120, blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "product_id", "base_plan_id"],
                name="uniq_store_product",
            )
        ]

    def __str__(self):
        return f"{self.provider}:{self.product_id}"


class Subscription(BaseModel):
    PROVIDER_APP_STORE = "app_store"
    PROVIDER_GOOGLE_PLAY = "google_play"
    PROVIDER_CHOICES = [(PROVIDER_APP_STORE, "App Store"), (PROVIDER_GOOGLE_PLAY, "Google Play")]

    STATUS_PENDING = "pending"
    STATUS_ACTIVE = "active"
    STATUS_GRACE = "grace"
    STATUS_BILLING_RETRY = "billing_retry"
    STATUS_ON_HOLD = "on_hold"
    STATUS_PAUSED = "paused"
    STATUS_EXPIRED = "expired"
    STATUS_REFUNDED = "refunded"
    STATUS_REVOKED = "revoked"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_GRACE, "Grace"),
        (STATUS_BILLING_RETRY, "Billing retry"),
        (STATUS_ON_HOLD, "On hold"),
        (STATUS_PAUSED, "Paused"),
        (STATUS_EXPIRED, "Expired"),
        (STATUS_REFUNDED, "Refunded"),
        (STATUS_REVOKED, "Revoked"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscriptions")
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    product_id = models.CharField(max_length=120)
    base_plan_id = models.CharField(max_length=120, blank=True, default="")
    plan = models.ForeignKey(Plan, null=True, blank=True, on_delete=models.SET_NULL, related_name="subscriptions")
    purchase_token = models.CharField(max_length=500, blank=True, default="", db_index=True)
    original_transaction_id = models.CharField(max_length=120, blank=True, default="", db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    expires_at = models.DateTimeField(null=True, blank=True)
    auto_renew = models.BooleanField(default=True)
    environment = models.CharField(max_length=20, default="production")
    latest_event_at = models.DateTimeField(null=True, blank=True)
    raw = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "original_transaction_id"],
                condition=~models.Q(original_transaction_id=""),
                name="uniq_subscription_original_transaction",
            ),
            models.UniqueConstraint(
                fields=["provider", "purchase_token"],
                condition=~models.Q(purchase_token=""),
                name="uniq_subscription_purchase_token",
            ),
        ]
        indexes = [models.Index(fields=["user", "status"])]

    def __str__(self):
        return f"{self.provider} {self.user_id} {self.status}"


class PurchaseEvent(BaseModel):
    STATUS_PROCESSED = "processed"
    STATUS_FAILED = "failed"
    STATUS_RECEIVED = "received"
    STATUS_CHOICES = [
        (STATUS_RECEIVED, "Received"),
        (STATUS_PROCESSED, "Processed"),
        (STATUS_FAILED, "Failed"),
    ]

    provider = models.CharField(max_length=20)
    event_id = models.CharField(max_length=200)
    type = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_RECEIVED)
    payload = models.JSONField(default=dict, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["provider", "event_id"], name="uniq_store_event")]
