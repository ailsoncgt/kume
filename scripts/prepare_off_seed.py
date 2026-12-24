#!/usr/bin/env python3
"""Build a curated Kume product seed JSONL(.gz) from the Open Food Facts CSV export.

Streams the official compressed tab-separated export without saving it to disk,
filters Brazilian products with enough useful data, keeps the top ``--limit``
ranked by scan popularity/completeness/nutrition/ingredients, and writes a
compact JSONL accepted by ``python manage.py off_import``.

Example:
    python scripts/prepare_off_seed.py --limit 1000 --output /tmp/off-br-seed-1000.jsonl.gz
"""

from __future__ import annotations

import argparse
import csv
import gzip
import heapq
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from catalog.codes import InvalidBarcode, normalize_barcode, normalize_off_tag  # noqa: E402
from content.categories_seed import CATEGORY_SEED  # noqa: E402

DEFAULT_SOURCE = "https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz"
USER_AGENT = "KumeSeedPrep/1.0 (contato@kumeapp.com.br)"
COUNTRY_TAGS = {"BR": {"brazil", "brasil"}}
NUTRIENT_COLUMNS = [
    "energy-kcal_100g",
    "proteins_100g",
    "carbohydrates_100g",
    "sugars_100g",
    "fat_100g",
    "saturated-fat_100g",
    "fiber_100g",
    "salt_100g",
    "sodium_100g",
]


def split_tags(value) -> list[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def parse_float(value):
    try:
        if value in (None, ""):
            return None
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def parse_int(value) -> int:
    try:
        if value in (None, ""):
            return 0
        return int(float(str(value)))
    except (TypeError, ValueError):
        return 0


def open_source(source: str):
    """Yield (binary_stream, is_gzip) from a local path or HTTP(S) URL."""
    if source.startswith(("http://", "https://")):
        request = urllib.request.Request(source, headers={"User-Agent": USER_AGENT})
        response = urllib.request.urlopen(request, timeout=120)
        final_url = response.geturl() or source
        return response, final_url.lower().split("?", 1)[0].endswith(".gz")
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(source)
    return path.open("rb"), path.suffix.lower() == ".gz"


def build_product(row: dict, active_category_tags: set[str]):
    try:
        barcode = normalize_barcode(row.get("code"))
    except InvalidBarcode:
        return None
    name = str(row.get("product_name") or "").strip()
    brand = str(row.get("brands") or "").strip()
    image = str(row.get("image_url") or row.get("image_small_url") or "").strip()
    if not name or not brand or not image:
        return None

    categories = split_tags(row.get("categories_tags"))
    normalized_categories = {normalize_off_tag(tag) for tag in categories if normalize_off_tag(tag)}
    if active_category_tags and not (normalized_categories & active_category_tags):
        return None

    ingredients_text = str(row.get("ingredients_text") or "").strip()
    nutriments = {}
    for column in NUTRIENT_COLUMNS:
        value = parse_float(row.get(column))
        if value is not None:
            nutriments[column] = value
    if not ingredients_text and not nutriments:
        return None

    completeness = parse_float(row.get("completeness")) or 0.0
    scans = parse_int(row.get("unique_scans_n"))
    last_modified = parse_int(row.get("last_modified_t"))
    nutrition_count = len(nutriments)
    ingredients_count = len([part for part in ingredients_text.split(",") if part.strip()]) if ingredients_text else 0
    rank = (
        scans,
        completeness,
        nutrition_count,
        min(ingredients_count, 20),
        int(bool(row.get("nutriscore_grade"))),
        int(bool(row.get("nova_group"))),
        last_modified,
    )
    product = {
        "code": barcode,
        "product_name": name,
        "brands": brand,
        "quantity": str(row.get("quantity") or "").strip(),
        "countries_tags": split_tags(row.get("countries_tags")),
        "categories_tags": categories,
        "ingredients_text": ingredients_text,
        "ingredients_analysis_tags": split_tags(row.get("ingredients_analysis_tags")),
        "allergens_tags": split_tags(row.get("allergens")),
        "traces_tags": split_tags(row.get("traces_tags")),
        "additives_tags": split_tags(row.get("additives_tags")),
        "nutriscore_grade": str(row.get("nutriscore_grade") or "").strip().lower(),
        "nova_group": parse_int(row.get("nova_group")) or None,
        "nutriments": nutriments,
        "image_front_url": image,
        "last_modified_t": last_modified or None,
        "lang": str(row.get("lang") or "").strip(),
    }
    return product, rank


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="URL ou caminho local do CSV(.gz) do OFF.")
    parser.add_argument("--country", default="BR", help="País (BR) ou 'all'.")
    parser.add_argument("--limit", type=int, default=1000, help="Quantidade de produtos selecionados (padrão: 1000).")
    parser.add_argument("--min-completeness", type=float, default=0.35, help="Completeness mínimo (0-1).")
    parser.add_argument("--output", default="off-br-seed.jsonl.gz", help="Arquivo JSONL.gz de saída.")
    parser.add_argument("--no-require-category", action="store_true", help="Não exigir match com as categorias do Kume.")
    parser.add_argument("--progress-every", type=int, default=250000, help="Log de progresso a cada N linhas (0 desliga).")
    args = parser.parse_args()

    if args.limit <= 0:
        raise SystemExit("--limit deve ser > 0")
    country = str(args.country or "BR").strip().upper()
    wanted_tags = None if country == "ALL" else COUNTRY_TAGS.get(country, {country.lower()})
    active_category_tags = set()
    if not args.no_require_category:
        active_category_tags = {
            normalize_off_tag(tag)
            for item in CATEGORY_SEED
            for tag in item.get("off_tags", [])
            if normalize_off_tag(tag)
        }

    started = time.time()
    heap: list[tuple[tuple, int, dict]] = []
    lines = 0
    eligible = 0
    seen_sequences = 0
    raw_stream, is_gzip = open_source(args.source)
    try:
        binary = gzip.GzipFile(fileobj=raw_stream, mode="rb") if is_gzip else raw_stream
        text = io.TextIOWrapper(binary, encoding="utf-8", errors="replace", newline="")
        csv.field_size_limit(20 * 1024 * 1024)
        reader = csv.DictReader(text, delimiter="\t")
        for row in reader:
            lines += 1
            if args.progress_every and lines % args.progress_every == 0:
                elapsed = time.time() - started
                print(
                    f"progress lines={lines} eligible={eligible} kept={len(heap)} elapsed={elapsed:.1f}s",
                    file=sys.stderr,
                )
            if wanted_tags is not None:
                tags = {normalize_off_tag(tag) for tag in split_tags(row.get("countries_tags"))}
                if not (tags & wanted_tags):
                    continue
            completeness = parse_float(row.get("completeness")) or 0.0
            if completeness < args.min_completeness:
                continue
            built = build_product(row, active_category_tags)
            if built is None:
                continue
            eligible += 1
            product, rank = built
            seen_sequences += 1
            entry = (rank, seen_sequences, product)
            if len(heap) < args.limit:
                heapq.heappush(heap, entry)
            elif rank > heap[0][0]:
                heapq.heapreplace(heap, entry)
    finally:
        try:
            raw_stream.close()
        except Exception:
            pass

    selected = [entry[2] for entry in sorted(heap, key=lambda item: item[0], reverse=True)]
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(output, "wt", encoding="utf-8", compresslevel=6) as handle:
        for product in selected:
            handle.write(json.dumps(product, ensure_ascii=False, separators=(",", ":")) + "\n")

    summary = {
        "source": args.source,
        "country": country,
        "lines": lines,
        "eligible": eligible,
        "selected": len(selected),
        "limit": args.limit,
        "min_completeness": args.min_completeness,
        "require_category": not args.no_require_category,
        "output": str(output),
        "output_bytes": output.stat().st_size,
        "elapsed_seconds": round(time.time() - started, 1),
    }
    if len(selected) < args.limit:
        summary["warning"] = f"Somente {len(selected)} produtos elegíveis para o limite {args.limit}"
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
