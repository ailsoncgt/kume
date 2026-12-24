from celery import shared_task

from scoring.methodology import get_active_methodology
from scoring.services import compute_and_store_quality


@shared_task
def rescore_product(product_id):
    from catalog.models import Product

    product = Product.objects.filter(pk=product_id).first()
    if product is None:
        return {"rescored": 0}
    compute_and_store_quality(product)
    return {"rescored": 1, "product_id": str(product_id)}


@shared_task
def rescore_all_products(methodology_version=None):
    from catalog.models import Product

    methodology = get_active_methodology()
    count = 0
    for product in Product.objects.all().iterator():
        compute_and_store_quality(product, methodology)
        count += 1
    return {"rescored": count, "version": methodology.get("version")}


@shared_task
def warm_user_scores(user_id):
    from accounts.models import User
    from library.models import Favorite, ScanHistoryItem
    from scoring.services import evaluate_product_for_user

    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return {"warmed": 0}
    count = 0
    favorites = Favorite.objects.filter(user=user).select_related("product__score")
    for favorite in favorites:
        evaluate_product_for_user(favorite.product, user)
        count += 1
    history = (
        ScanHistoryItem.objects.filter(user=user, product__isnull=False)
        .select_related("product__score")
        .order_by("-scanned_at")[:100]
    )
    for item in history:
        evaluate_product_for_user(item.product, user)
        count += 1
    return {"warmed": count, "user_id": str(user_id)}
