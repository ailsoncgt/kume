from django.conf import settings
from django.db import models

from core.models import BaseModel


class FamilyMember(BaseModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="family_members")
    name = models.CharField(max_length=120)
    goal = models.CharField(max_length=50, blank=True, default="")
    restrictions = models.JSONField(default=list, blank=True)
    allergies = models.JSONField(default=list, blank=True)
    avoid_additives = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.name} ({self.owner_id})"
