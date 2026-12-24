from django.contrib import admin

from ledger.models import LedgerEntry, PointAccount


@admin.register(PointAccount)
class PointAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "balance", "lifetime_approved", "updated_at")
    search_fields = ("user__name", "user__email", "user__handle")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(LedgerEntry)
class LedgerEntryAdmin(admin.ModelAdmin):
    list_display = ("user", "amount", "kind", "source", "status", "approved_at", "created_at")
    list_filter = ("status", "source", "kind")
    search_fields = ("user__name", "user__email", "idempotency_key", "reference_id")
    readonly_fields = ("id", "created_at", "updated_at")
