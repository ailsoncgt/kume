from django.contrib import admin

from content.models import AppConfig, Category, MethodologyVersion


@admin.register(AppConfig)
class AppConfigAdmin(admin.ModelAdmin):
    list_display = ("key", "min_app_version_ios", "min_app_version_android", "updated_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "parent", "order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(MethodologyVersion)
class MethodologyVersionAdmin(admin.ModelAdmin):
    list_display = ("version", "is_active", "published_at", "updated_at")
    list_filter = ("is_active",)
    readonly_fields = ("id", "created_at", "updated_at")
