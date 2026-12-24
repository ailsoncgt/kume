from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from core.exceptions import validation_error
from library.models import ScanHistoryItem
from scoring.services import evaluate_product, get_user_language, get_user_profile_dict

PERIOD_DAYS = {"week": 7, "month": 30}


def _brief_product(product) -> dict:
    score = getattr(product, "score", None)
    return {
        "id": str(product.id),
        "name": product.name,
        "brand": product.brand,
        "quality": {
            "score": score.quality_score if score else None,
            "label": score.quality_label if score else "unknown",
        },
    }


def compute_insights(user, period: str = "week") -> dict:
    if period not in PERIOD_DAYS:
        raise validation_error("Período inválido.", {"period": ["Use week ou month."]})
    now = timezone.now()
    start = now - timedelta(days=PERIOD_DAYS[period])
    profile = get_user_profile_dict(user)
    language = get_user_language(user)
    scans = list(
        ScanHistoryItem.objects.filter(user=user, scanned_at__gte=start)
        .select_related("product", "product__score")
        .order_by("scanned_at")
    )
    scored = []
    alerts_count = 0
    for item in scans:
        if item.product_id is None:
            continue
        score = getattr(item.product, "score", None)
        if score is not None and score.quality_score is not None:
            scored.append((item.product, score.quality_score))
        evaluation = evaluate_product(item.product, profile, language=language)
        alerts_count += len(evaluation["safety"]["alerts"])
    average_quality = round(sum(score for _, score in scored) / len(scored), 1) if scored else None
    best = max(scored, key=lambda pair: pair[1], default=None)
    worst = min(scored, key=lambda pair: pair[1], default=None)
    return {
        "period": period,
        "start": start,
        "end": now,
        "scans_count": len(scans),
        "scored_scans": len(scored),
        "average_quality": average_quality,
        "best_product": _brief_product(best[0]) if best else None,
        "worst_product": _brief_product(worst[0]) if worst else None,
        "alerts_count": alerts_count,
    }
