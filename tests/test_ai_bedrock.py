import json

import pytest

from contributions.models import Submission, SubmissionPhoto
from contributions.services import run_extraction
from integrations.ai.bedrock import BedrockExtractionError
from integrations.ai.extractor import extract_product
from integrations.storage import save_bytes
from tests.helpers import create_user

BEDROCK_JSON = {
    "data": {
        "name": "Leite Condensado",
        "brand": "Marca Boa",
        "quantity": "395 g",
        "ingredients_text": "leite integral, açúcar",
        "ingredients": [
            {"position": 1, "text": "Leite integral", "is_additive": False},
            {"position": 2, "text": "Açúcar", "is_additive": False},
        ],
        "additives": ["e330", "INS 621"],
        "allergens": ["Milk"],
        "traces": ["Gluten"],
        "nutrition": {"energy_kcal_100g": 320, "proteins_100g": 8},
        "attributes": {"nutriscore_grade": "D", "nova_group": 3, "vegan": False, "unknown": 1},
    },
    "confidence": {"name": 0.97, "allergens": 0.65, "quantity": 1.5, "bad": "x"},
}


class FakeBedrockClient:
    def __init__(self, response_text, fail=False):
        self.calls = []
        self.response_text = response_text
        self.fail = fail

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("throttled")
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": self.response_text}]}},
            "usage": {"inputTokens": 100, "outputTokens": 50},
            "stopReason": "end_turn",
        }


@pytest.fixture
def photo_key():
    key = "test_ai/front.png"
    save_bytes(key, b"\x89PNG-fake-bytes")
    return key


def use_bedrock(settings, monkeypatch, response_text=None, *, fail=False):
    settings.AI_PROVIDER = "bedrock"
    settings.AI_MODEL = "amazon.nova-lite-v1:0"
    settings.AI_AWS_REGION = "us-east-1"
    client = FakeBedrockClient(response_text if response_text is not None else json.dumps(BEDROCK_JSON), fail=fail)
    created = {}

    def factory(service_name, **kwargs):
        created["service"] = service_name
        created["kwargs"] = kwargs
        return client

    monkeypatch.setattr("boto3.client", factory)
    return client, created


def test_extract_with_bedrock_parses_and_normalizes(settings, monkeypatch, photo_key):
    client, created = use_bedrock(settings, monkeypatch)
    result = extract_product(
        "7891234567890",
        [{"kind": "front", "object_key": photo_key, "content_type": "image/png"}],
    )
    assert created["service"] == "bedrock-runtime"
    assert created["kwargs"] == {"region_name": "us-east-1"}
    assert result["provider"] == "bedrock"
    assert result["model"] == "amazon.nova-lite-v1:0"
    data = result["data"]
    assert data["name"] == "Leite Condensado"
    assert data["brand"] == "Marca Boa"
    assert data["quantity"] == "395 g"
    assert data["additives"] == ["INS 330", "INS 621"]
    assert data["allergens"] == ["milk"]
    assert data["traces"] == ["gluten"]
    assert data["ingredients"][0] == {"position": 1, "text": "Leite integral", "is_additive": False}
    assert data["attributes"] == {"nutriscore_grade": "d", "nova_group": 3, "vegan": False}
    assert data["nutrition"]["energy_kcal_100g"] == 320
    assert result["confidence"] == {"name": 0.97, "allergens": 0.65, "quantity": 1.0}
    assert result["raw"]["provider"] == "bedrock"
    assert result["raw"]["usage"]["inputTokens"] == 100

    call = client.calls[0]
    assert call["modelId"] == "amazon.nova-lite-v1:0"
    assert call["inferenceConfig"]["temperature"] == 0
    assert call["inferenceConfig"]["maxTokens"] == settings.AI_MAX_TOKENS
    assert call["system"][0]["text"].startswith("Você é um leitor de rótulos")
    content = call["messages"][0]["content"]
    image_block = next(block for block in content if "image" in block)
    assert image_block["image"]["format"] == "png"
    assert image_block["image"]["source"]["bytes"].startswith(b"\x89PNG")
    assert any("7891234567890" in block.get("text", "") for block in content if "text" in block)


def test_extract_with_bedrock_accepts_fenced_json(settings, monkeypatch, photo_key):
    use_bedrock(settings, monkeypatch, response_text="```json\n" + json.dumps(BEDROCK_JSON) + "\n```")
    result = extract_product("123", [{"kind": "front", "object_key": photo_key, "content_type": "image/jpeg"}])
    assert result["data"]["name"] == "Leite Condensado"


@pytest.mark.parametrize(
    "response_text",
    ["not json at all", "```json\n{broken\n```", "", "[1, 2, 3]"],
)
def test_extract_with_bedrock_invalid_response(settings, monkeypatch, photo_key, response_text):
    use_bedrock(settings, monkeypatch, response_text=response_text)
    with pytest.raises(BedrockExtractionError):
        extract_product("123", [{"kind": "front", "object_key": photo_key, "content_type": "image/png"}])


def test_bedrock_requires_model_photos_and_handles_client_errors(settings, monkeypatch, photo_key):
    client, _ = use_bedrock(settings, monkeypatch)
    settings.AI_MODEL = ""
    with pytest.raises(BedrockExtractionError):
        extract_product("123", [{"kind": "front", "object_key": photo_key}])

    settings.AI_MODEL = "model-x"
    with pytest.raises(BedrockExtractionError):
        extract_product("123", [])

    with pytest.raises(BedrockExtractionError):
        extract_product("123", [{"kind": "front", "object_key": "does/not/exist.png"}])

    failing_client, _ = use_bedrock(settings, monkeypatch, fail=True)
    with pytest.raises(BedrockExtractionError):
        extract_product("123", [{"kind": "front", "object_key": photo_key, "content_type": "image/png"}])
    assert failing_client.calls


def _safe_bedrock_json():
    payload = json.loads(json.dumps(BEDROCK_JSON))
    payload["data"]["allergens"] = []
    payload["data"]["traces"] = []
    payload["confidence"] = {"name": 0.95, "brand": 0.9, "quantity": 0.9, "ingredients_text": 0.88, "allergens": 0.9}
    return payload


def test_unknown_ai_provider_raises(settings):
    settings.AI_PROVIDER = "unknown-provider"
    with pytest.raises(RuntimeError):
        extract_product("123", [])


def test_run_extraction_with_bedrock_marks_in_review(settings, monkeypatch, photo_key):
    use_bedrock(settings, monkeypatch, response_text=json.dumps(_safe_bedrock_json()))
    user = create_user(name="Bedrock User")
    submission = Submission.objects.create(user=user, barcode="7891234567800", status=Submission.STATUS_PROCESSING)
    SubmissionPhoto.objects.create(
        submission=submission,
        kind="front",
        object_key=photo_key,
        content_type="image/png",
    )
    run_extraction(submission.id)
    submission.refresh_from_db()
    assert submission.status == Submission.STATUS_IN_REVIEW
    assert submission.extracted_data["name"] == "Leite Condensado"
    assert submission.extraction.provider == "bedrock"
    assert submission.extraction.model == "amazon.nova-lite-v1:0"
    assert submission.extraction.status == "completed"


def test_run_extraction_with_bedrock_allergen_escalates(settings, monkeypatch, photo_key):
    use_bedrock(settings, monkeypatch, response_text=json.dumps(BEDROCK_JSON))
    user = create_user(name="Bedrock Allergen")
    submission = Submission.objects.create(user=user, barcode="7891234567810", status=Submission.STATUS_PROCESSING)
    SubmissionPhoto.objects.create(submission=submission, kind="front", object_key=photo_key, content_type="image/png")
    run_extraction(submission.id)
    submission.refresh_from_db()
    assert submission.status == Submission.STATUS_ESCALATED


def test_run_extraction_with_bedrock_low_confidence_escalates(settings, monkeypatch, photo_key):
    low_confidence = {"data": BEDROCK_JSON["data"], "confidence": {"name": 0.4}}
    use_bedrock(settings, monkeypatch, response_text=json.dumps(low_confidence))
    user = create_user(name="Bedrock Escalate")
    submission = Submission.objects.create(user=user, barcode="7891234567801", status=Submission.STATUS_PROCESSING)
    SubmissionPhoto.objects.create(submission=submission, kind="front", object_key=photo_key, content_type="image/png")
    run_extraction(submission.id)
    submission.refresh_from_db()
    assert submission.status == Submission.STATUS_ESCALATED


def test_run_extraction_bedrock_failure_escalates_with_error(settings, monkeypatch, photo_key):
    use_bedrock(settings, monkeypatch, fail=True)
    user = create_user(name="Bedrock Fail")
    submission = Submission.objects.create(user=user, barcode="7891234567802", status=Submission.STATUS_PROCESSING)
    SubmissionPhoto.objects.create(submission=submission, kind="front", object_key=photo_key, content_type="image/png")
    run_extraction(submission.id)
    submission.refresh_from_db()
    assert submission.status == Submission.STATUS_ESCALATED
    assert submission.extraction.status == "failed"
    assert "bedrock" in submission.extraction.error.lower() or "Bedrock" in submission.extraction.error
