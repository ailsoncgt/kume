from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import BaseModel


class ScanHistoryItem(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="scan_history")
    barcode = models.CharField(max_length=20, db_index=True)
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="scan_history"
    )
    source = models.CharField(max_length=30, default="scan")
    scanned_at = models.DateTimeField(default=timezone.now, db_index=True)
    client_scan_id = models.UUIDField(null=True, blank=True)

    class Meta:
        ordering = ["-scanned_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "client_scan_id"],
                condition=models.Q(client_scan_id__isnull=False),
                name="uniq_history_client_scan_per_user",
            ),
            models.UniqueConstraint(
                fields=["user", "barcode", "scanned_at"],
                name="uniq_history_user_barcode_time",
            ),
        ]
        indexes = [models.Index(fields=["user", "-scanned_at"])]


class Favorite(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="favorites")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="favorited_by")

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "product"], name="uniq_favorite_user_product")]


class ShoppingListItem(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shopping_items")
    product = models.ForeignKey(
        "catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="shopping_items"
    )
    custom_name = models.CharField(max_length=200, blank=True, default="")
    quantity = models.CharField(max_length=50, blank=True, default="")
    checked = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(product__isnull=False) | ~models.Q(custom_name=""),
                name="shopping_item_requires_product_or_name",
            )
        ]
