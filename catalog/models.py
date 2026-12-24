from django.db import models
from django.utils import timezone

from core.models import BaseModel


class Additive(BaseModel):
    RISK_LOW = "low"
    RISK_MODERATE = "moderate"
    RISK_HIGH = "high"
    RISK_UNKNOWN = "unknown"
    RISK_CHOICES = [
        (RISK_LOW, "Low"),
        (RISK_MODERATE, "Moderate"),
        (RISK_HIGH, "High"),
        (RISK_UNKNOWN, "Unknown"),
    ]

    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=200, blank=True)
    aliases = models.JSONField(default=list, blank=True)
    function = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    risk_level = models.CharField(max_length=20, choices=RISK_CHOICES, default=RISK_UNKNOWN)
    sources = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.name}".strip()


class Product(BaseModel):
    STATUS_PUBLISHED = "published"
    STATUS_DRAFT = "draft"
    STATUS_HIDDEN = "hidden"
    STATUS_CHOICES = [
        (STATUS_PUBLISHED, "Published"),
        (STATUS_DRAFT, "Draft"),
        (STATUS_HIDDEN, "Hidden"),
    ]

    barcode = models.CharField(max_length=20, unique=True)
    barcode_display = models.CharField(max_length=20, blank=True)
    name = models.CharField(max_length=300)
    brand = models.CharField(max_length=200, blank=True)
    quantity = models.CharField(max_length=100, blank=True)
    slug = models.CharField(max_length=120, unique=True)
    categories = models.ManyToManyField("content.Category", through="ProductCategory", related_name="products", blank=True)
    ingredients_text = models.TextField(blank=True)
    ingredients = models.JSONField(default=list, blank=True)
    additives = models.ManyToManyField(Additive, through="ProductAdditive", related_name="products", blank=True)
    allergens_present = models.JSONField(default=list, blank=True)
    traces = models.JSONField(default=list, blank=True)
    nutrition = models.JSONField(default=dict, blank=True)
    attributes = models.JSONField(default=dict, blank=True)
    image_urls = models.JSONField(default=list, blank=True)
    source_name = models.CharField(max_length=80, default="Kume")
    source_url = models.CharField(max_length=500, blank=True)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    raw_source = models.JSONField(default=dict, blank=True)
    data_version = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PUBLISHED, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["name"]),
            models.Index(fields=["brand"]),
            models.Index(fields=["status", "name"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.barcode})"

    def save(self, *args, **kwargs):
        if self.status == self.STATUS_PUBLISHED and self.published_at is None:
            self.published_at = timezone.now()
        super().save(*args, **kwargs)


class ProductCategory(BaseModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="product_categories")
    category = models.ForeignKey("content.Category", on_delete=models.CASCADE, related_name="product_categories")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["product", "category"], name="uniq_product_category")]


class ProductAdditive(BaseModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="product_additives")
    additive = models.ForeignKey(Additive, on_delete=models.CASCADE, related_name="product_additives")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["product", "additive"], name="uniq_product_additive")]


class ProductSlugAlias(BaseModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="slug_aliases")
    slug = models.CharField(max_length=120, unique=True)

    class Meta:
        ordering = ["-created_at"]


class ProductSourceSnapshot(BaseModel):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="snapshots")
    source = models.CharField(max_length=80)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True)
    raw_payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
