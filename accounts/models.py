from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models

from core.models import BaseModel


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, firebase_uid, email=None, name="", password=None, **extra_fields):
        if not firebase_uid:
            raise ValueError("firebase_uid é obrigatório.")
        email = (email or "").strip().lower() or None
        user = self.model(firebase_uid=firebase_uid, email=email, name=name or "", **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, firebase_uid, email=None, password=None, name="Admin", **extra_fields):
        if not password:
            raise ValueError("Superuser precisa de senha.")
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        user = self.model(firebase_uid=firebase_uid, email=(email or "").strip().lower() or None, name=name, **extra_fields)
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.set_password(password)
        user.save(using=self._db)
        return user


class User(AbstractBaseUser, PermissionsMixin, BaseModel):
    firebase_uid = models.CharField(max_length=128, unique=True)
    email = models.EmailField(null=True, blank=True, unique=True)
    name = models.CharField(max_length=250, blank=True)
    country = models.ForeignKey("core.Country", null=True, blank=True, on_delete=models.SET_NULL, related_name="users")
    handle = models.CharField(max_length=80, unique=True, null=True, blank=True)
    profile_photo = models.CharField(max_length=500, blank=True)
    language = models.CharField(max_length=10, default="pt-BR")
    sign_in_provider = models.CharField(max_length=50, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    review_suspended = models.BooleanField(default=False)
    sanction_reason = models.TextField(blank=True)
    sanctioned_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "firebase_uid"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name or self.handle or self.firebase_uid

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)


class UserProfile(BaseModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    # Legacy fields (still used by older clients / family scoring compatibility)
    goal = models.CharField(max_length=50, blank=True)
    restrictions = models.JSONField(default=list, blank=True)
    avoid_additives = models.JSONField(default=list, blank=True)
    # Perfis v1 quiz answers
    goals = models.JSONField(default=list, blank=True)
    priorities = models.JSONField(default=list, blank=True)
    behavior = models.CharField(max_length=30, blank=True, default="")
    context = models.CharField(max_length=30, blank=True, default="")
    allergies = models.JSONField(default=list, blank=True)
    intolerances = models.JSONField(default=list, blank=True)
    preferences = models.JSONField(default=list, blank=True)
    restrictions_none = models.BooleanField(default=False)
    answers = models.JSONField(default=dict, blank=True)
    quiz_version = models.CharField(max_length=20, blank=True, default="")
    version = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"Perfil de {self.user_id}"


class UserSettings(BaseModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="settings")
    language = models.CharField(max_length=10, default="pt-BR")
    push_enabled = models.BooleanField(default=True)
    hide_name_in_league = models.BooleanField(default=False)
    privacy = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return f"Configurações de {self.user_id}"
