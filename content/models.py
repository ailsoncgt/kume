from django.db import models

from core.models import BaseModel


class AppConfig(BaseModel):
    key = models.CharField(max_length=50, unique=True, default="default")
    min_app_version_ios = models.CharField(max_length=20, blank=True, default="")
    min_app_version_android = models.CharField(max_length=20, blank=True, default="")
    flags = models.JSONField(default=dict, blank=True)
    texts = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return f"AppConfig {self.key}"


class Category(BaseModel):
    slug = models.CharField(max_length=120, unique=True)
    name = models.CharField(max_length=160)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")
    icon = models.CharField(max_length=80, blank=True)
    order = models.PositiveIntegerField(default=0)
    off_tags = models.JSONField(default=list, blank=True)
    translations = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name_plural = "Categories"

    def localized_name(self, language: str = "pt-BR") -> str:
        code = "en" if str(language or "").lower().startswith("en") else "pt-br"
        translations = self.translations if isinstance(self.translations, dict) else {}
        normalized = {
            str(key).strip().lower().replace("_", "-"): str(value).strip()
            for key, value in translations.items()
            if value not in (None, "")
        }
        return normalized.get(code) or self.name

    def __str__(self):
        return self.name


class MethodologyVersion(BaseModel):
    version = models.CharField(max_length=20, unique=True)
    weights = models.JSONField(default=dict, blank=True)
    sources = models.JSONField(default=list, blank=True)
    changelog = models.TextField(blank=True)
    is_active = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_active:
            MethodologyVersion.objects.exclude(pk=self.pk).update(is_active=False)

    def __str__(self):
        return f"Methodology {self.version}"
