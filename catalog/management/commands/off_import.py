"""Import products from an Open Food Facts JSONL dump.

Default scope is Brazil (`--country BR`), matching the initial Kume catalog.
The OFF daily export (JSONL) is available at https://world.openfoodfacts.org/data.

Usage:
    python manage.py off_import --file /path/openfoodfacts-products.jsonl --country BR --limit 500
    python manage.py off_import --file /path/dump.jsonl.gz --dry-run
    python manage.py off_import --s3-bucket kume-prd-private-files --s3-key imports/off-br.jsonl.gz --country BR
"""

from __future__ import annotations

import gzip
import io
import json
from contextlib import contextmanager
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from catalog.codes import InvalidBarcode, normalize_off_tag
from catalog.services import ingest_mapped_product
from integrations.openfoodfacts.mapper import map_off_product
from integrations.storage import open_object_stream

COUNTRY_TAGS = {
    "BR": {"brazil", "brasil"},
}


class _StreamAdapter(io.RawIOBase):
    """Adapt boto3 StreamingBody (or any read-only stream) to RawIOBase."""

    def __init__(self, stream):
        self._stream = stream

    def readable(self) -> bool:
        return True

    def readinto(self, buffer):
        data = self._stream.read(len(buffer))
        size = len(data)
        buffer[:size] = data
        return size

    def close(self):
        try:
            self._stream.close()
        finally:
            super().close()


@contextmanager
def _open_dump_text(file_path: str | None, s3_bucket: str | None, s3_key: str | None):
    if file_path and (s3_bucket or s3_key):
        raise CommandError("Use --file OU --s3-bucket/--s3-key, não ambos.")
    if bool(s3_bucket) != bool(s3_key):
        raise CommandError("Informe --s3-bucket e --s3-key juntos.")
    if not file_path and not s3_bucket:
        raise CommandError("Informe --file ou --s3-bucket/--s3-key.")

    raw = None
    text = None
    try:
        if file_path:
            path = Path(file_path)
            if not path.is_file():
                raise CommandError(f"Arquivo não encontrado: {path}")
            raw = path.open("rb")
            is_gzip = path.suffix.lower() == ".gz"
        else:
            try:
                body = open_object_stream(s3_key, bucket=s3_bucket)
            except Exception as exc:
                raise CommandError(f"Falha ao abrir s3://{s3_bucket}/{s3_key}: {type(exc).__name__}") from exc
            raw = io.BufferedReader(_StreamAdapter(body))
            is_gzip = str(s3_key).lower().endswith(".gz")

        binary = gzip.GzipFile(fileobj=raw, mode="rb") if is_gzip else raw
        text = io.TextIOWrapper(binary, encoding="utf-8", errors="replace")
        yield text
    finally:
        if text is not None:
            try:
                text.close()
            except Exception:
                pass
        if raw is not None:
            try:
                raw.close()
            except Exception:
                pass


class Command(BaseCommand):
    help = "Importa produtos do dump JSONL do Open Food Facts (padrão: Brasil)."

    def add_arguments(self, parser):
        parser.add_argument("--file", dest="file", help="Caminho local do dump JSONL (ou .jsonl.gz).")
        parser.add_argument("--s3-bucket", dest="s3_bucket", help="Bucket S3 do dump (streaming, sem copiar para disco).")
        parser.add_argument("--s3-key", dest="s3_key", help="Chave/objeto S3 do dump (use .gz para gzip).")
        parser.add_argument("--country", dest="country", default="BR", help="Código do país (ex.: BR) ou 'all'. Padrão: BR.")
        parser.add_argument("--limit", dest="limit", type=int, default=0, help="Limite de produtos importados (0 = sem limite).")
        parser.add_argument("--dry-run", dest="dry_run", action="store_true", help="Mapeia sem gravar no banco.")

    def handle(self, *args, **options):
        country = str(options["country"] or "BR").strip().upper()
        if country == "ALL":
            wanted_tags = None
        else:
            wanted_tags = COUNTRY_TAGS.get(country, {country.lower()})
        limit = int(options["limit"] or 0)
        dry_run = bool(options["dry_run"])

        summary = {
            "lines": 0,
            "matched": 0,
            "imported": 0,
            "skipped_country": 0,
            "invalid": 0,
            "errors": 0,
            "dry_run": dry_run,
            "country": country,
        }

        try:
            with _open_dump_text(options.get("file"), options.get("s3_bucket"), options.get("s3_key")) as handle:
                for line in handle:
                    if limit and (summary["imported"] if not dry_run else summary["matched"]) >= limit:
                        break
                    text = line.strip()
                    if not text:
                        continue
                    summary["lines"] += 1
                    try:
                        raw = json.loads(text)
                    except ValueError:
                        summary["invalid"] += 1
                        continue
                    if isinstance(raw, dict) and isinstance(raw.get("product"), dict) and "code" not in raw:
                        raw = raw["product"]
                    if not isinstance(raw, dict):
                        summary["invalid"] += 1
                        continue
                    if wanted_tags is not None:
                        tags = {normalize_off_tag(tag) for tag in (raw.get("countries_tags") or [])}
                        if not (tags & wanted_tags):
                            summary["skipped_country"] += 1
                            continue
                    summary["matched"] += 1
                    try:
                        canonical = map_off_product(raw)
                        if dry_run:
                            continue
                        ingest_mapped_product(
                            canonical,
                            source_name="Open Food Facts",
                            source_url=f"https://world.openfoodfacts.org/product/{canonical['barcode']}",
                            raw_source={"product": raw, "source": "Open Food Facts"},
                        )
                        summary["imported"] += 1
                    except (InvalidBarcode, ValueError):
                        summary["invalid"] += 1
                        summary["matched"] -= 1
                    except Exception as exc:  # pragma: no cover - defensive
                        summary["errors"] += 1
                        self.stderr.write(f"Erro na linha {summary['lines']}: {type(exc).__name__}")
        except CommandError:
            raise
        except Exception as exc:
            raise CommandError(f"Falha ao ler o dump do Open Food Facts: {type(exc).__name__}") from exc

        self.stdout.write(self.style.SUCCESS(json.dumps(summary, ensure_ascii=False)))
