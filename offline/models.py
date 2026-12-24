from django.db import models

from core.models import BaseModel


class OfflinePack(BaseModel):
    slug = models.CharField(max_length=80, unique=True)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    scope = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class OfflinePackVersion(BaseModel):
    pack = models.ForeignKey(OfflinePack, on_delete=models.CASCADE, related_name="versions")
    version = models.PositiveIntegerField()
    product_count = models.PositiveIntegerField(default=0)
    size_bytes = models.PositiveIntegerField(default=0)
    checksum_sha256 = models.CharField(max_length=64, blank=True)
    data_key = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["pack", "version"], name="uniq_offline_pack_version")]

    def __str__(self):
        return f"{self.pack.slug} v{self.version}"


class OfflinePackChange(BaseModel):
    CHANGE_UPSERT = "upsert"
    CHANGE_DELETE = "delete"
    CHANGE_CHOICES = [(CHANGE_UPSERT, "Upsert"), (CHANGE_DELETE, "Delete")]

    pack = models.ForeignKey(OfflinePack, on_delete=models.CASCADE, related_name="changes")
    version = models.PositiveIntegerField()
    product_id = models.UUIDField(db_index=True)
    change = models.CharField(max_length=10, choices=CHANGE_CHOICES, default=CHANGE_UPSERT)
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["version", "created_at"]
        indexes = [models.Index(fields=["pack", "version"])]
