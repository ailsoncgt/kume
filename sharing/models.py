from django.conf import settings
from django.db import models

from core.models import BaseModel

SHARE_CHANNELS = ("whatsapp", "instagram", "facebook", "x", "copy_link", "other")


class ShareEvent(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="share_events")
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE, related_name="share_events")
    channel = models.CharField(max_length=20)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["product", "-created_at"])]

    def __str__(self):
        return f"{self.channel} {self.product_id} by {self.user_id}"
