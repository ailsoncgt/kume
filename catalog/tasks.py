from celery import shared_task
from django.conf import settings

from catalog import services


@shared_task
def fetch_off_product(ean: str):
    """Fetch a product from Open Food Facts in the background (rate-limited by queue)."""
    if not settings.OFF_ENABLED:
        return {"fetched": False, "reason": "off_disabled"}
    product = services.fetch_and_ingest_off(ean, enqueue_on_failure=False)
    return {"fetched": product is not None, "product_id": str(product.id) if product else None}


@shared_task
def refresh_stale_products(limit: int = 50):
    if not settings.OFF_ENABLED:
        return {"refreshed": 0, "reason": "off_disabled"}
    from catalog.models import Product

    refreshed = 0
    for product in Product.objects.filter(source_name="Open Food Facts").order_by("source_updated_at")[:limit]:
        if services.fetch_and_ingest_off(product.barcode, enqueue_on_failure=False):
            refreshed += 1
    return {"refreshed": refreshed}
