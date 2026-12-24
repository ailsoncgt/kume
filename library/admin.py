from django.contrib import admin

from library.models import Favorite, ScanHistoryItem, ShoppingListItem


@admin.register(ScanHistoryItem)
class ScanHistoryItemAdmin(admin.ModelAdmin):
    list_display = ("user", "barcode", "source", "scanned_at")
    search_fields = ("barcode", "user__name", "user__email")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ShoppingListItem)
class ShoppingListItemAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "custom_name", "quantity", "checked")
    readonly_fields = ("id", "created_at", "updated_at")
