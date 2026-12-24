from __future__ import annotations

from datetime import datetime, timezone

from catalog.codes import (
    additive_tag_from_off,
    normalize_barcode,
    normalize_off_tag,
)

NUTRIENT_KEYS = {
    "energy-kcal_100g": "energy_kcal_100g",
    "proteins_100g": "proteins_100g",
    "carbohydrates_100g": "carbohydrates_100g",
    "sugars_100g": "sugars_100g",
    "fat_100g": "fat_100g",
    "saturated-fat_100g": "saturated_fat_100g",
    "fiber_100g": "fiber_100g",
    "salt_100g": "salt_100g",
    "sodium_100g": "sodium_100g",
}

# Open Food Facts v3.6 moved nutrition values from the flat `nutriments` object
# to `nutrition.aggregated_set.nutrients` (keyed by nutrient id, e.g. "proteins").
# The value below maps nutrient id -> (canonical key, unit kind).
V3_NUTRIENT_KEYS = {
    "energy-kcal": ("energy_kcal_100g", "kcal"),
    "proteins": ("proteins_100g", "g"),
    "carbohydrates": ("carbohydrates_100g", "g"),
    "sugars": ("sugars_100g", "g"),
    "fat": ("fat_100g", "g"),
    "saturated-fat": ("saturated_fat_100g", "g"),
    "fiber": ("fiber_100g", "g"),
    "salt": ("salt_100g", "g"),
    "sodium": ("sodium_100g", "g"),
}


def _to_float(value):
    try:
        if value in (None, ""):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_nutrient_unit(value, unit, kind: str):
    if value is None:
        return None
    unit = str(unit or "").strip().lower()
    if kind == "g":
        if unit == "mg":
            return value / 1000.0
        if unit in {"µg", "μg", "mcg", "ug"}:
            return value / 1_000_000.0
        if unit == "kg":
            return value * 1000.0
    elif kind == "kcal" and unit == "kj":
        return value / 4.184
    return value


def _nutrition_from_v3(product: dict) -> dict:
    raw_nutrition = product.get("nutrition")
    if not isinstance(raw_nutrition, dict):
        return {}
    nutrients = None
    aggregated = raw_nutrition.get("aggregated_set")
    if isinstance(aggregated, dict) and isinstance(aggregated.get("nutrients"), dict):
        nutrients = aggregated["nutrients"]
    if not isinstance(nutrients, dict):
        input_sets = raw_nutrition.get("input_sets")
        if isinstance(input_sets, list):
            for input_set in input_sets:
                if (
                    isinstance(input_set, dict)
                    and str(input_set.get("per") or "").lower() in {"100g", "100ml"}
                    and isinstance(input_set.get("nutrients"), dict)
                ):
                    nutrients = input_set["nutrients"]
                    break
    if not isinstance(nutrients, dict):
        return {}
    result = {}
    for nutrient_id, (target, kind) in V3_NUTRIENT_KEYS.items():
        entry = nutrients.get(nutrient_id)
        if not isinstance(entry, dict):
            continue
        source_per = str(entry.get("source_per") or "").strip().lower()
        if source_per and source_per not in {"100g", "100ml"}:
            continue
        value = _to_float(entry.get("value"))
        if value is None:
            value = _to_float(entry.get("value_computed"))
        value = _normalize_nutrient_unit(value, entry.get("unit"), kind)
        if value is not None:
            result[target] = value
    return result


def _clean_ingredients(product: dict) -> list[dict]:
    raw = product.get("ingredients")
    items: list[dict] = []
    if isinstance(raw, list) and raw:
        for index, item in enumerate(raw, start=1):
            if isinstance(item, dict):
                text = str(item.get("text") or item.get("id") or "").strip()
            else:
                text = str(item).strip()
            if not text:
                continue
            items.append({"position": index, "text": text, "is_additive": bool(item.get("id", "").startswith("en:e")) if isinstance(item, dict) else False})
        if items:
            return items
    ingredients_text = str(product.get("ingredients_text") or "").strip()
    if not ingredients_text:
        return []
    for index, part in enumerate(ingredients_text.split(","), start=1):
        text = part.strip()
        if text:
            items.append({"position": index, "text": text, "is_additive": False})
    return items


def map_off_product(product: dict, ean_hint: str | None = None) -> dict:
    """Map an Open Food Facts v3 product object to Kume's canonical dict."""
    if not isinstance(product, dict):
        raise ValueError("Payload de produto inválido.")
    raw_code = product.get("code") or ean_hint
    barcode = normalize_barcode(raw_code)

    additives: list[str] = []
    for tag in list(product.get("additives_tags") or []) + list(product.get("additives_original_tags") or []):
        code = additive_tag_from_off(tag)
        if code and code not in additives:
            additives.append(code)

    allergens = []
    for tag in product.get("allergens_tags") or []:
        code = normalize_off_tag(tag)
        if code and code not in allergens:
            allergens.append(code)
    traces = []
    for tag in product.get("traces_tags") or []:
        code = normalize_off_tag(tag)
        if code and code not in traces:
            traces.append(code)

    categories = []
    for tag in product.get("categories_tags") or []:
        code = normalize_off_tag(tag)
        if code and code not in categories:
            categories.append(code)

    attributes: dict = {}
    grade = str(product.get("nutriscore_grade") or "").strip().lower()
    if grade in {"a", "b", "c", "d", "e"}:
        attributes["nutriscore_grade"] = grade
    try:
        nova = product.get("nova_group")
        attributes["nova_group"] = int(nova) if nova not in (None, "") else None
    except (TypeError, ValueError):
        attributes["nova_group"] = None
    analysis = [str(tag).lower() for tag in (product.get("ingredients_analysis_tags") or [])]
    if "en:vegan" in analysis:
        attributes["vegan"] = True
    elif "en:non-vegan" in analysis:
        attributes["vegan"] = False
    if "en:vegetarian" in analysis:
        attributes["vegetarian"] = True
    elif "en:non-vegetarian" in analysis:
        attributes["vegetarian"] = False

    nutriments = product.get("nutriments") if isinstance(product.get("nutriments"), dict) else {}
    nutrition = {
        target: _to_float(nutriments.get(source))
        for source, target in NUTRIENT_KEYS.items()
        if source in nutriments
    }
    # v3.6+: flat `nutriments` may be empty and values live in `nutrition.aggregated_set.nutrients`.
    for target, value in _nutrition_from_v3(product).items():
        if nutrition.get(target) is None:
            nutrition[target] = value

    image_urls = []
    for field in ("image_front_url", "image_ingredients_url", "image_nutrition_url"):
        url = product.get(field)
        if url:
            image_urls.append(url)
    for field in ("image_front_small_url",):
        if not image_urls and product.get(field):
            image_urls.append(product.get(field))

    updated_at = None
    last_modified = product.get("last_modified_t")
    try:
        if last_modified:
            updated_at = datetime.fromtimestamp(int(last_modified), tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        updated_at = None

    name = str(product.get("product_name") or product.get("product_name_pt") or "").strip()
    brand = str(product.get("brands") or "").strip()
    if brand and "," in brand:
        brand = brand.split(",", 1)[0].strip()

    return {
        "barcode": barcode,
        "name": name or "Produto sem nome",
        "brand": brand,
        "quantity": str(product.get("quantity") or "").strip(),
        "categories_tags": categories,
        "ingredients_text": str(product.get("ingredients_text") or "").strip(),
        "ingredients": _clean_ingredients(product),
        "additives": additives,
        "allergens": allergens,
        "traces": traces,
        "nutrition": nutrition,
        "attributes": attributes,
        "image_urls": image_urls,
        "source_updated_at": updated_at,
        "lang": product.get("lang") or "",
    }
