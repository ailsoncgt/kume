import csv
import gzip
import io
import json

import pytest
from django.core.management import CommandError, call_command

from catalog.models import Product

BRAZIL_PRODUCT = {
    "code": "7891234567890",
    "product_name": "Brigadeiro Gourmet",
    "brands": "Marca Brasileira",
    "quantity": "200 g",
    "countries_tags": ["en:brazil"],
    "nutriscore_grade": "d",
    "nova_group": 4,
    "ingredients_text": "leite condensado, chocolate",
    "allergens_tags": ["en:milk"],
    "additives_tags": ["en:e330"],
}
FRANCE_PRODUCT = {
    "code": "3017620422003",
    "product_name": "Pâte à tartiner",
    "brands": "Marque FR",
    "countries_tags": ["en:france"],
    "nutriscore_grade": "e",
}


def write_dump(tmp_path, lines):
    path = tmp_path / "off.jsonl"
    with path.open("w", encoding="utf-8") as handle:
        for line in lines:
            handle.write(line + "\n")
    return path


def run_command(*args):
    out = io.StringIO()
    call_command("off_import", *args, stdout=out)
    return json.loads(out.getvalue())


def test_off_import_brazil_filters_and_ingests(tmp_path):
    path = write_dump(
        tmp_path,
        [
            json.dumps(BRAZIL_PRODUCT),
            json.dumps(FRANCE_PRODUCT),
            json.dumps({"code": "123", "product_name": "Inválido", "countries_tags": ["en:brazil"]}),
            "{not-json",
            json.dumps(["not", "a", "dict"]),
            "",
        ],
    )
    summary = run_command("--file", str(path), "--country", "BR")
    assert summary["country"] == "BR"
    assert summary["lines"] == 5
    assert summary["skipped_country"] == 1
    assert summary["invalid"] == 3
    assert summary["imported"] == 1
    assert summary["errors"] == 0

    product = Product.objects.get(barcode="7891234567890")
    assert product.name == "Brigadeiro Gourmet"
    assert product.brand == "Marca Brasileira"
    assert product.source_name == "Open Food Facts"
    assert product.allergens_present == ["milk"]
    assert product.additives.filter(code="INS 330").exists()
    assert product.score.quality_score == 28  # D(40) - NOVA 4(10) - 1 aditivo(2)
    assert not Product.objects.filter(barcode="3017620422003").exists()


def test_off_import_dry_run_and_limit(tmp_path):
    second_brazil = dict(BRAZIL_PRODUCT, code="7891234567891", product_name="Segundo")
    third_brazil = dict(BRAZIL_PRODUCT, code="7891234567892", product_name="Terceiro")
    path = write_dump(tmp_path, [json.dumps(BRAZIL_PRODUCT), json.dumps(second_brazil), json.dumps(third_brazil)])

    dry = run_command("--file", str(path), "--dry-run")
    assert dry["dry_run"] is True
    assert dry["matched"] == 3
    assert dry["imported"] == 0
    assert not Product.objects.exists()

    limited = run_command("--file", str(path), "--limit", "2")
    assert limited["imported"] == 2
    assert Product.objects.count() == 2

    unlimited = run_command("--file", str(path), "--country", "all")
    assert unlimited["imported"] == 3
    assert Product.objects.count() == 3


def test_off_import_missing_file_raises_command_error(tmp_path):
    with pytest.raises(CommandError):
        call_command("off_import", "--file", str(tmp_path / "missing.jsonl"))


def test_off_import_accepts_gzip_local_file(tmp_path):
    path = tmp_path / "off.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write(json.dumps(BRAZIL_PRODUCT) + "\n")
        handle.write(json.dumps(FRANCE_PRODUCT) + "\n")

    summary = run_command("--file", str(path), "--country", "BR")
    assert summary["lines"] == 2
    assert summary["matched"] == 1
    assert summary["skipped_country"] == 1
    assert summary["imported"] == 1
    assert Product.objects.filter(barcode="7891234567890").exists()


def test_off_import_streams_gzip_from_s3(monkeypatch):
    from integrations import storage

    class FakeBody(io.BytesIO):
        pass

    class FakeS3:
        def __init__(self):
            self.calls = []

        def get_object(self, Bucket, Key):
            self.calls.append((Bucket, Key))
            return {"Body": FakeBody(payload)}

    payload = gzip.compress((json.dumps(BRAZIL_PRODUCT) + "\n" + json.dumps(FRANCE_PRODUCT) + "\n").encode())
    fake = FakeS3()
    monkeypatch.setattr(storage, "_get_s3_client", lambda: fake)

    summary = run_command(
        "--s3-bucket",
        "kume-private",
        "--s3-key",
        "imports/off-br.jsonl.gz",
        "--country",
        "BR",
    )
    assert fake.calls == [("kume-private", "imports/off-br.jsonl.gz")]
    assert summary["lines"] == 2
    assert summary["matched"] == 1
    assert summary["skipped_country"] == 1
    assert summary["imported"] == 1
    assert Product.objects.filter(barcode="7891234567890").exists()


def test_off_import_source_arguments_validation(tmp_path):
    with pytest.raises(CommandError):
        call_command("off_import")
    with pytest.raises(CommandError):
        call_command("off_import", "--s3-bucket", "bucket-only")
    with pytest.raises(CommandError):
        call_command("off_import", "--s3-key", "key-only")
    path = write_dump(tmp_path, [json.dumps(BRAZIL_PRODUCT)])
    with pytest.raises(CommandError):
        call_command("off_import", "--file", str(path), "--s3-bucket", "b", "--s3-key", "k")


def test_prepare_off_seed_ranks_brazil_products_and_builds_off_rows(tmp_path, monkeypatch):
    import scripts.prepare_off_seed as prepare

    headers = [
        "code",
        "last_modified_t",
        "product_name",
        "quantity",
        "brands",
        "categories_tags",
        "countries_tags",
        "ingredients_text",
        "ingredients_analysis_tags",
        "allergens",
        "traces_tags",
        "additives_tags",
        "nutriscore_grade",
        "nova_group",
        "unique_scans_n",
        "completeness",
        "image_url",
        "energy-kcal_100g",
        "proteins_100g",
        "carbohydrates_100g",
        "sugars_100g",
        "fat_100g",
        "saturated-fat_100g",
        "fiber_100g",
        "salt_100g",
        "sodium_100g",
        "lang",
    ]
    rows = [
        {
            "code": "7891234567890",
            "last_modified_t": "1790000000",
            "product_name": "Biscoito Integral",
            "quantity": "200 g",
            "brands": "Marca BR",
            "categories_tags": "en:biscuits,en:snacks",
            "countries_tags": "en:brazil",
            "ingredients_text": "farinha integral, açúcar",
            "ingredients_analysis_tags": "en:vegetarian",
            "allergens": "en:milk,en:soybeans",
            "traces_tags": "en:nuts",
            "additives_tags": "en:e322",
            "nutriscore_grade": "b",
            "nova_group": "3",
            "unique_scans_n": "100",
            "completeness": "0.9",
            "image_url": "https://images.openfoodfacts.org/front.jpg",
            "energy-kcal_100g": "400",
            "proteins_100g": "8",
            "carbohydrates_100g": "60",
            "sugars_100g": "12",
            "fat_100g": "10",
            "saturated-fat_100g": "3",
            "fiber_100g": "5",
            "salt_100g": "0.5",
            "sodium_100g": "0.2",
            "lang": "pt",
        },
        {
            "code": "7891234567891",
            "last_modified_t": "1790000001",
            "product_name": "Suco de Uva",
            "quantity": "1 L",
            "brands": "Marca BR",
            "categories_tags": "en:beverages,en:juices",
            "countries_tags": "en:brazil",
            "ingredients_text": "uva, água",
            "ingredients_analysis_tags": "en:vegan",
            "allergens": "",
            "traces_tags": "",
            "additives_tags": "",
            "nutriscore_grade": "c",
            "nova_group": "2",
            "unique_scans_n": "1",
            "completeness": "0.5",
            "image_url": "https://images.openfoodfacts.org/juice.jpg",
            "energy-kcal_100g": "50",
            "proteins_100g": "0",
            "carbohydrates_100g": "12",
            "sugars_100g": "12",
            "fat_100g": "0",
            "saturated-fat_100g": "0",
            "fiber_100g": "",
            "salt_100g": "0",
            "sodium_100g": "0",
            "lang": "pt",
        },
        {
            "code": "3017620422003",
            "last_modified_t": "1790000002",
            "product_name": "Produit France",
            "brands": "Marque FR",
            "categories_tags": "en:biscuits",
            "countries_tags": "en:france",
            "ingredients_text": "sucre",
            "allergens": "",
            "traces_tags": "",
            "additives_tags": "",
            "nutriscore_grade": "e",
            "nova_group": "4",
            "unique_scans_n": "999",
            "completeness": "1.0",
            "image_url": "https://images.openfoodfacts.org/fr.jpg",
            "energy-kcal_100g": "500",
            "lang": "fr",
        },
        {
            "code": "7891234567892",
            "last_modified_t": "1790000003",
            "product_name": "Sem imagem",
            "brands": "Marca BR",
            "categories_tags": "en:biscuits",
            "countries_tags": "en:brazil",
            "ingredients_text": "trigo",
            "completeness": "0.8",
            "unique_scans_n": "500",
            "image_url": "",
            "lang": "pt",
        },
    ]

    source = tmp_path / "off.csv.gz"
    with gzip.open(source, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, delimiter="\t")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in headers})

    output = tmp_path / "seed.jsonl.gz"
    monkeypatch.setattr(
        "sys.argv",
        ["prepare_off_seed.py", "--source", str(source), "--limit", "2", "--output", str(output)],
    )
    assert prepare.main() == 0

    lines = gzip.open(output, "rt", encoding="utf-8").read().splitlines()
    assert len(lines) == 2
    first, second = (json.loads(line) for line in lines)
    assert first["code"] == "7891234567890"
    assert first["product_name"] == "Biscoito Integral"
    assert second["code"] == "7891234567891"

    from integrations.openfoodfacts.mapper import map_off_product

    canonical_first = map_off_product(first)
    assert canonical_first["name"] == "Biscoito Integral"
    assert canonical_first["additives"] == ["INS 322"]
    assert canonical_first["allergens"] == ["milk", "soybeans"]
    assert canonical_first["traces"] == ["nuts"]
    assert canonical_first["nutrition"]["proteins_100g"] == 8.0
    assert canonical_first["image_urls"] == ["https://images.openfoodfacts.org/front.jpg"]
    assert "biscuits" in canonical_first["categories_tags"]
