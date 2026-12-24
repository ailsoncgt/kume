from django.db import models

from core.models import BaseModel


class ProductScore(BaseModel):
    product = models.OneToOneField("catalog.Product", on_delete=models.CASCADE, related_name="score")
    quality_score = models.PositiveSmallIntegerField(null=True, blank=True)
    quality_label = models.CharField(max_length=20, default="unknown")
    scoring_version = models.CharField(max_length=20, default="v1")
    computed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.product_id}: {self.quality_score} ({self.quality_label})"
