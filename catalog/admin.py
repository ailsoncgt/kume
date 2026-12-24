from django.contrib import admin

from catalog.models import (
    Additive,
    Product,
    ProductAdditive,
    ProductCategory,
    ProductSlugAlias,
    ProductSourceSnapshot,
)


@admin.register(Additive)
class AdditiveAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "risk_level", "is_active")
    search_fields = ("code", "name")
    list_filter = ("risk_level", "is_active")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "brand", "barcode", "status", "source_name", "data_version", "updated_at")
    search_fields = ("name", "brand", "barcode")
    list_filter = ("status", "source_name")
    readonly_fields = ("id", "created_at", "updated_at", "slug", "barcode")
    exclude = ("slug",)


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ("product", "category")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ProductAdditive)
class ProductAdditiveAdmin(admin.ModelAdmin):
    list_display = ("product", "additive")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ProductSlugAlias)
class ProductSlugAliasAdmin(admin.ModelAdmin):
    list_display = ("slug", "product", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ProductSourceSnapshot)
class ProductSourceSnapshotAdmin(admin.ModelAdmin):
    list_display = ("product", "source", "source_updated_at", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")
