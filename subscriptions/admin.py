from django.contrib import admin

from subscriptions.models import Plan, PurchaseEvent, StoreProduct, Subscription


class StoreProductInline(admin.TabularInline):
    model = StoreProduct
    extra = 0


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "price", "currency", "period", "is_active")
    list_filter = ("is_active", "period")
    inlines = [StoreProductInline]
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "provider", "product_id", "status", "expires_at", "updated_at")
    list_filter = ("provider", "status")
    search_fields = ("user__name", "user__email", "original_transaction_id", "purchase_token")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(PurchaseEvent)
class PurchaseEventAdmin(admin.ModelAdmin):
    list_display = ("provider", "event_id", "type", "status", "created_at", "processed_at")
    list_filter = ("provider", "status")
    search_fields = ("event_id", "type")
    readonly_fields = ("id", "created_at", "updated_at")
