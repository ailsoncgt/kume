from django.contrib import admin

from profiles.models import ProfileIdentity


@admin.register(ProfileIdentity)
class ProfileIdentityAdmin(admin.ModelAdmin):
    list_display = ("user", "version", "chosen_profile", "computed_at", "updated_at")
    search_fields = ("user__name", "user__email", "user__handle")
    readonly_fields = ("id", "created_at", "updated_at", "computed_at")
