from __future__ import annotations

from django.conf import settings


def _fake_extract_product(barcode: str, photos: list[dict] | None = None) -> dict:
    photos = photos or []
    data = {
        "name": "Produto Submetido",
        "brand": "Marca",
        "quantity": "100 g",
        "ingredients_text": "Arroz, feijão",
        "ingredients": [
            {"position": 1, "text": "Arroz", "is_additive": False},
            {"position": 2, "text": "Feijão", "is_additive": False},
        ],
        "additives": [],
        "allergens": [],
        "traces": [],
        "nutrition": {},
        "attributes": {},
        "image_urls": [],
    }
    confidence = {"name": 0.95, "brand": 0.92, "quantity": 0.9, "ingredients_text": 0.9, "allergens": 0.85}
    raw = {"provider": "fake", "photos": len(photos), "model": "fake-v1"}
    return {"data": data, "confidence": confidence, "raw": raw, "provider": "fake", "model": "fake-v1"}


def extract_product(barcode: str, photos: list[dict] | None = None) -> dict:
    """AI label extraction.

    Providers:
      - `fake` (default): deterministic, used in dev/tests.
      - `bedrock`: AWS Bedrock Converse API (vision model configured by AI_MODEL).

    Given a barcode and uploaded photo metadata, returns structured product data
    plus per-field confidence. Real providers plug into this same function
    without touching contributions.
    """
    provider = (settings.AI_PROVIDER or "fake").strip().lower()
    if provider == "bedrock":
        from integrations.ai.bedrock import extract_with_bedrock

        return extract_with_bedrock(barcode, photos)
    if provider == "fake":
        return _fake_extract_product(barcode, photos)
    raise RuntimeError(f"AI provider '{provider}' não implementado.")
