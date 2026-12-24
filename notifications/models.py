from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import BaseModel


class Device(BaseModel):
    TYPE_IOS = "ios"
    TYPE_ANDROID = "android"
    TYPE_WEB = "web"
    TYPE_CHOICES = [(TYPE_IOS, "iOS"), (TYPE_ANDROID, "Android"), (TYPE_WEB, "Web")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="devices")
    registration_id = models.CharField(max_length=255, unique=True)
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    device_id = models.CharField(max_length=128, db_index=True)
    active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user_id} {self.type} {self.device_id}"


class Notification(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    type = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    data = models.JSONField(default=dict, blank=True)
    dedup_key = models.CharField(max_length=160, unique=True, null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["user", "read_at"]),
        ]

    def __str__(self):
        return f"{self.type} -> {self.user_id}"
