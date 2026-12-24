from django.contrib import admin

from sharing.models import ShareEvent


@admin.register(ShareEvent)
class ShareEventAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "channel", "created_at")
    list_filter = ("channel",)
    readonly_fields = ("id", "created_at", "updated_at")
