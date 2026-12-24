from __future__ import annotations

import httpx
from django.conf import settings

FIELDS = ",".join(
    [
        "code",
        "product_name",
        "brands",
        "quantity",
        "categories_tags",
        "ingredients_text",
        "ingredients",
        "additives_tags",
        "additives_original_tags",
        "allergens_tags",
        "traces_tags",
        "nutriscore_grade",
        "nova_group",
        "nutriments",
        "nutrition",
        "ingredients_analysis_tags",
        "image_front_url",
        "image_ingredients_url",
        "image_nutrition_url",
        "last_modified_t",
        "lang",
    ]
)


class OFFError(Exception):
    pass


class OFFNotFound(OFFError):
    pass


class OFFRateLimited(OFFError):
    pass


class OFFUnavailable(OFFError):
    pass


def fetch_product(barcode: str) -> dict:
    """Fetch a single product from the Open Food Facts v3 API.

    Returns the raw product object. Raises OFFNotFound / OFFRateLimited /
    OFFUnavailable. Callers must map the payload with `map_off_product`.
    """
    base = settings.OFF_API_BASE_URL.rstrip("/")
    version = settings.OFF_API_VERSION
    url = f"{base}/api/{version}/product/{barcode}.json"
    headers = {"User-Agent": settings.OFF_USER_AGENT, "Accept": "application/json"}
    auth = None
    if settings.OFF_BASIC_AUTH_USER:
        auth = (settings.OFF_BASIC_AUTH_USER, settings.OFF_BASIC_AUTH_PASSWORD)
    timeout = float(settings.OFF_TIMEOUT_SECONDS)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, headers=headers, auth=auth) as client:
            response = client.get(url, params={"fields": FIELDS, "product_type": "food"})
    except httpx.TimeoutException as exc:
        raise OFFUnavailable("Timeout ao consultar o Open Food Facts.") from exc
    except httpx.HTTPError as exc:
        raise OFFUnavailable("Falha de rede ao consultar o Open Food Facts.") from exc

    if response.status_code == 404:
        raise OFFNotFound("Produto não encontrado no Open Food Facts.")
    if response.status_code == 429:
        raise OFFRateLimited("Rate limit do Open Food Facts atingido.")
    if response.status_code == 503:
        raise OFFUnavailable("Open Food Facts indisponível (503).")
    if response.status_code in (301, 302, 303, 307, 308):
        # Redirect to another product-type server (beauty/pet food/etc.)
        raise OFFNotFound("Produto não é do tipo food no Open Food Facts.")
    if response.status_code >= 500:
        raise OFFUnavailable(f"Open Food Facts retornou {response.status_code}.")
    if response.status_code != 200:
        raise OFFUnavailable(f"Resposta inesperada do Open Food Facts ({response.status_code}).")

    try:
        data = response.json()
    except ValueError as exc:
        raise OFFUnavailable("Resposta inválida do Open Food Facts.") from exc
    if not isinstance(data, dict):
        raise OFFUnavailable("Resposta inválida do Open Food Facts.")
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    if result.get("id") == "product_not_found":
        raise OFFNotFound("Produto não encontrado no Open Food Facts.")
    product = data.get("product")
    if data.get("status") != "success" or not isinstance(product, dict):
        if data.get("status") == "failure":
            raise OFFNotFound("Produto não encontrado no Open Food Facts.")
        raise OFFUnavailable("Resposta inválida do Open Food Facts.")
    raw_code = product.get("code")
    if raw_code not in (None, ""):
        if str(raw_code).lstrip("0") != barcode.lstrip("0"):
            raise OFFUnavailable("Código retornado pelo Open Food Facts não confere.")
    return product
