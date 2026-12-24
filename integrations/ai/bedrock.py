"""AWS Bedrock label extractor (Converse API).

Reads the uploaded submission photos from storage, asks a vision model for a
strict JSON extraction and normalizes the result to the same shape as the
fake extractor. Failures raise so `contributions.services.run_extraction`
can record them and escalate the submission to human review.
"""

from __future__ import annotations

import json

from django.conf import settings

from catalog.codes import canonical_additive_code
from integrations.storage import read_bytes

FORMAT_BY_CONTENT_TYPE = {
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/png": "png",
    "image/webp": "webp",
}

SYSTEM_PROMPT = (
    "Você é um leitor de rótulos de produtos alimentícios. "
    "Analise as fotos (frente e ingredientes) e extraia os dados do produto. "
    "Responda SOMENTE com um objeto JSON válido, sem texto ao redor, no formato: "
    '{"data": {"name": "", "brand": "", "quantity": "", "ingredients_text": "", '
    '"ingredients": [{"position": 1, "text": "", "is_additive": false}], '
    '"additives": ["INS 000"], "allergens": [], "traces": [], '
    '"nutrition": {"energy_kcal_100g": null, "proteins_100g": null, "sugars_100g": null}, '
    '"attributes": {"nutriscore_grade": null, "nova_group": null, "vegan": null, "vegetarian": null}}, '
    '"confidence": {"name": 0.0, "brand": 0.0, "quantity": 0.0, "ingredients_text": 0.0, "allergens": 0.0}}. '
    "Use códigos de aditivo no padrão INS (ex.: INS 621). Não invente dados que não estejam legíveis; "
    "marque confiança baixa quando o rótulo estiver ilegível ou parcialmente visível."
)


class BedrockExtractionError(RuntimeError):
    pass


def _client():
    import boto3

    kwargs = {"region_name": settings.AI_AWS_REGION or "us-east-1"}
    return boto3.client("bedrock-runtime", **kwargs)


def _strip_json(text: str) -> dict:
    if not isinstance(text, str):
        raise BedrockExtractionError("Resposta vazia do modelo.")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise BedrockExtractionError("Resposta do modelo não contém JSON.")
    try:
        parsed = json.loads(cleaned[start : end + 1])
    except ValueError as exc:
        raise BedrockExtractionError("JSON inválido retornado pelo modelo.") from exc
    if not isinstance(parsed, dict):
        raise BedrockExtractionError("JSON retornado pelo modelo não é um objeto.")
    return parsed


def _string_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return result


def _normalize_ingredients(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    result = []
    for index, item in enumerate(value, start=1):
        if isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            if text:
                result.append(
                    {
                        "position": int(item.get("position") or index),
                        "text": text,
                        "is_additive": bool(item.get("is_additive", False)),
                    }
                )
        elif isinstance(item, str) and item.strip():
            result.append({"position": index, "text": item.strip(), "is_additive": False})
    return result


def _normalize_payload(payload: dict) -> tuple[dict, dict]:
    raw_data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    raw_confidence = payload.get("confidence") if isinstance(payload.get("confidence"), dict) else {}
    attributes = raw_data.get("attributes") if isinstance(raw_data.get("attributes"), dict) else {}
    cleaned_attributes = {}
    for key in ("nutriscore_grade", "nova_group", "vegan", "vegetarian"):
        if key in attributes and attributes[key] is not None:
            cleaned_attributes[key] = attributes[key]
    grade = cleaned_attributes.get("nutriscore_grade")
    if isinstance(grade, str):
        cleaned_attributes["nutriscore_grade"] = grade.strip().lower()
    if cleaned_attributes.get("nutriscore_grade") not in {"a", "b", "c", "d", "e"}:
        cleaned_attributes.pop("nutriscore_grade", None)
    nutrition = raw_data.get("nutrition") if isinstance(raw_data.get("nutrition"), dict) else {}
    additives = [canonical_additive_code(item) for item in _string_list(raw_data.get("additives"))]
    additives = [code for code in additives if code]
    data = {
        "name": str(raw_data.get("name") or "Produto Submetido").strip() or "Produto Submetido",
        "brand": str(raw_data.get("brand") or "").strip(),
        "quantity": str(raw_data.get("quantity") or "").strip(),
        "ingredients_text": str(raw_data.get("ingredients_text") or "").strip(),
        "ingredients": _normalize_ingredients(raw_data.get("ingredients")),
        "additives": additives,
        "allergens": [tag.lower() for tag in _string_list(raw_data.get("allergens"))],
        "traces": [tag.lower() for tag in _string_list(raw_data.get("traces"))],
        "nutrition": nutrition,
        "attributes": cleaned_attributes,
        "image_urls": [],
    }
    confidence = {}
    for key, value in raw_confidence.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            confidence[str(key)] = max(0.0, min(1.0, float(value)))
    return data, confidence


def extract_with_bedrock(barcode: str, photos: list[dict] | None = None) -> dict:
    model_id = (settings.AI_MODEL or "").strip()
    if not model_id:
        raise BedrockExtractionError("AI_MODEL não configurado para o provider bedrock.")
    photos = photos or []
    if not photos:
        raise BedrockExtractionError("Nenhuma foto disponível para extração.")

    content_blocks: list[dict] = []
    for photo in photos[:4]:
        if not isinstance(photo, dict):
            continue
        key = photo.get("object_key")
        if not key:
            continue
        try:
            raw_bytes = read_bytes(key)
        except FileNotFoundError as exc:
            raise BedrockExtractionError(f"Arquivo da foto não encontrado: {photo.get('kind') or 'foto'}") from exc
        content_type = str(photo.get("content_type") or "image/jpeg").lower()
        image_format = FORMAT_BY_CONTENT_TYPE.get(content_type, "jpeg")
        content_blocks.append({"image": {"format": image_format, "source": {"bytes": raw_bytes}}})
        content_blocks.append({"text": f"Foto: {photo.get('kind') or 'produto'}"})
    if not content_blocks:
        raise BedrockExtractionError("Nenhuma foto válida para extração.")
    content_blocks.append({"text": f"Código de barras: {barcode}. Extraia os dados do rótulo no JSON exigido."})

    try:
        response = _client().converse(
            modelId=model_id,
            system=[{"text": SYSTEM_PROMPT}],
            messages=[{"role": "user", "content": content_blocks}],
            inferenceConfig={"maxTokens": int(settings.AI_MAX_TOKENS), "temperature": 0},
        )
    except BedrockExtractionError:
        raise
    except Exception as exc:
        raise BedrockExtractionError(f"Falha ao chamar o AWS Bedrock: {type(exc).__name__}") from exc

    content = response.get("output", {}).get("message", {}).get("content", []) if isinstance(response, dict) else []
    text_parts = [block.get("text", "") for block in content if isinstance(block, dict) and block.get("text")]
    text = "\n".join(text_parts).strip()
    if not text:
        raise BedrockExtractionError("Modelo não retornou texto.")
    parsed = _strip_json(text)
    data, confidence = _normalize_payload(parsed)
    return {
        "data": data,
        "confidence": confidence,
        "raw": {
            "provider": "bedrock",
            "model": model_id,
            "usage": response.get("usage") if isinstance(response, dict) else None,
            "stopReason": response.get("stopReason") if isinstance(response, dict) else None,
        },
        "provider": "bedrock",
        "model": model_id,
    }
