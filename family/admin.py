from django.contrib import admin

from family.models import FamilyMember


@admin.register(FamilyMember)
class FamilyMemberAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "goal", "created_at")
    search_fields = ("name", "owner__name", "owner__email")
    readonly_fields = ("id", "created_at", "updated_at")
