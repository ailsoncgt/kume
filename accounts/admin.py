from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from accounts.models import User, UserProfile, UserSettings


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("-created_at",)
    list_display = ("name", "email", "handle", "firebase_uid", "is_active", "is_staff")
    search_fields = ("name", "email", "handle", "firebase_uid")
    readonly_fields = ("id", "created_at", "updated_at", "last_login")
    fieldsets = (
        (None, {"fields": ("id", "firebase_uid", "password")}),
        ("Dados", {"fields": ("name", "email", "country", "handle", "profile_photo", "language", "sign_in_provider")}),
        ("Permissões", {"fields": ("is_active", "is_staff", "is_superuser", "review_suspended", "sanction_reason", "sanctioned_at", "groups", "user_permissions")}),
        ("Datas", {"fields": ("created_at", "updated_at", "last_login")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("firebase_uid", "email", "name", "password1", "password2", "is_staff")}),
    )


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "goal", "version", "updated_at")
    search_fields = ("user__name", "user__email", "user__handle")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(UserSettings)
class UserSettingsAdmin(admin.ModelAdmin):
    list_display = ("user", "language", "push_enabled", "hide_name_in_league", "updated_at")
    readonly_fields = ("id", "created_at", "updated_at")
