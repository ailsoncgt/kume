from django.contrib import admin

from offline.models import OfflinePack, OfflinePackChange, OfflinePackVersion


@admin.register(OfflinePack)
class OfflinePackAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "updated_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(OfflinePackVersion)
class OfflinePackVersionAdmin(admin.ModelAdmin):
    list_display = ("pack", "version", "product_count", "size_bytes", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(OfflinePackChange)
class OfflinePackChangeAdmin(admin.ModelAdmin):
    list_display = ("pack", "version", "product_id", "change", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")
