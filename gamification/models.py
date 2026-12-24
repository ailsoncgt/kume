from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import BaseModel

DEFAULT_LEVELS = [
    {"order": 1, "code": "novato", "name": "Novato", "min_points": 0, "can_review": False, "can_suggest_correction": False},
    {"order": 2, "code": "colaborador", "name": "Colaborador", "min_points": 100, "can_review": False, "can_suggest_correction": True},
    {"order": 3, "code": "revisor", "name": "Revisor", "min_points": 500, "can_review": True, "can_suggest_correction": True},
    {"order": 4, "code": "especialista", "name": "Especialista", "min_points": 1500, "can_review": True, "can_suggest_correction": True},
]

DEFAULT_POINT_RULES = [
    {"action": "submission_approved", "points": 100, "description": "Contribuição aprovada"},
    {"action": "review", "points": 20, "description": "Revisão concluída"},
]


class LevelRule(BaseModel):
    order = models.PositiveSmallIntegerField(unique=True)
    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    min_points = models.PositiveIntegerField(default=0)
    can_review = models.BooleanField(default=False)
    can_suggest_correction = models.BooleanField(default=False)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return f"{self.order}. {self.name} ({self.min_points}+)"


class PointRule(BaseModel):
    action = models.CharField(max_length=80, unique=True)
    points = models.PositiveIntegerField(default=0)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["action"]

    def __str__(self):
        return f"{self.action}: {self.points}"


class Badge(BaseModel):
    code = models.CharField(max_length=60, unique=True)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    icon = models.CharField(max_length=80, blank=True)
    criteria = models.JSONField(default=dict, blank=True)
    order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class UserBadge(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="user_badges")
    badge = models.ForeignKey(Badge, on_delete=models.CASCADE, related_name="awarded_to")
    unlocked_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-unlocked_at"]
        constraints = [models.UniqueConstraint(fields=["user", "badge"], name="uniq_user_badge")]


class LeagueWeek(BaseModel):
    STATUS_OPEN = "open"
    STATUS_CLOSED = "closed"
    start_at = models.DateTimeField(unique=True)
    end_at = models.DateTimeField()
    status = models.CharField(max_length=10, default=STATUS_OPEN)

    class Meta:
        ordering = ["-start_at"]

    def __str__(self):
        return f"Semana {self.start_at.date()}"


class LeagueGroup(BaseModel):
    week = models.ForeignKey(LeagueWeek, on_delete=models.CASCADE, related_name="groups")
    tier = models.CharField(max_length=30, default="bronze")
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["created_at"]


class LeagueMembership(BaseModel):
    group = models.ForeignKey(LeagueGroup, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="league_memberships")
    points = models.PositiveIntegerField(default=0)
    rank = models.PositiveIntegerField(null=True, blank=True)
    zone = models.CharField(max_length=20, blank=True, default="")

    class Meta:
        ordering = ["rank"]
        constraints = [models.UniqueConstraint(fields=["group", "user"], name="uniq_league_membership")]
