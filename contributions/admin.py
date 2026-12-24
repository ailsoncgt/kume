from django.contrib import admin

from contributions.models import (
    ProductCorrection,
    ProductRequest,
    RequestSubscription,
    ReviewAction,
    Submission,
    SubmissionExtraction,
    SubmissionPhoto,
    UploadTicket,
)


class SubmissionPhotoInline(admin.TabularInline):
    model = SubmissionPhoto
    extra = 0


@admin.register(ProductRequest)
class ProductRequestAdmin(admin.ModelAdmin):
    list_display = ("barcode", "status", "demand_count", "fulfilled_product", "created_at")
    list_filter = ("status",)
    search_fields = ("barcode",)
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(RequestSubscription)
class RequestSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "request", "notified_at", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(UploadTicket)
class UploadTicketAdmin(admin.ModelAdmin):
    list_display = ("user", "barcode", "kind", "uploaded_at", "consumed_at", "expires_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "barcode", "status", "created_at", "reviewed_at")
    list_filter = ("status",)
    search_fields = ("barcode", "user__name", "user__email")
    inlines = [SubmissionPhotoInline]
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(SubmissionPhoto)
class SubmissionPhotoAdmin(admin.ModelAdmin):
    list_display = ("submission", "kind", "object_key", "size")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(SubmissionExtraction)
class SubmissionExtractionAdmin(admin.ModelAdmin):
    list_display = ("submission", "provider", "model", "status", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ProductCorrection)
class ProductCorrectionAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "status", "created_at")
    list_filter = ("status",)
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ReviewAction)
class ReviewActionAdmin(admin.ModelAdmin):
    list_display = ("reviewer", "decision", "submission", "correction", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")
