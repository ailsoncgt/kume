from django.conf import settings
from django.db import models

from core.models import BaseModel


class ProfileIdentity(BaseModel):
    """Persisted Perfis v1 state: canonical answers, override and snapshot."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile_identity")
    version = models.CharField(max_length=20, default="perfis-v1")
    answers = models.JSONField(default=dict, blank=True)
    chosen_profile = models.CharField(max_length=20, blank=True, default="")
    result = models.JSONField(default=dict, blank=True)
    computed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Profile identity"
        verbose_name_plural = "Profile identities"

    def __str__(self):
        return f"{self.user_id}: {(self.result or {}).get('primary') or '?'} ({self.version})"
