from django.contrib import admin

from notifications.models import Device, Notification


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("user", "type", "device_id", "active", "last_seen_at")
    list_filter = ("active", "type")
    search_fields = ("registration_id", "device_id", "user__name", "user__email")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("user", "type", "title", "read_at", "created_at")
    list_filter = ("type",)
    search_fields = ("title", "user__name", "user__email")
    readonly_fields = ("id", "created_at", "updated_at")
