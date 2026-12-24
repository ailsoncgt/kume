from __future__ import annotations

import gzip
import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from catalog.models import Product
from catalog.services import build_product_payload
from core.exceptions import not_found
from integrations.storage import read_bytes, save_bytes
from offline.models import OfflinePack, OfflinePackChange, OfflinePackVersion


def _normalize_json(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def _meta_line(pack, from_version, to_version, full: bool) -> str:
    return json.dumps(
        {
            "type": "meta",
            "pack_id": str(pack.id),
            "slug": pack.slug,
            "from_version": from_version,
            "to_version": to_version,
            "full": full,
        }
    )


def build_pack_release(pack: OfflinePack, *, full_snapshot: bool = True) -> OfflinePackVersion:
    """Build a new immutable release: change rows + optional full gzip snapshot."""
    with transaction.atomic():
        latest = OfflinePackVersion.objects.filter(pack=pack).order_by("-version").first()
        version = (latest.version if latest else 0) + 1
        previous_changes: dict = {}
        for change in OfflinePackChange.objects.filter(pack=pack, version__lte=version - 1).order_by("version", "created_at"):
            previous_changes[change.product_id] = change
        current_ids = set()
        product_count = 0
        snapshot_lines = []
        for product in (
            Product.objects.filter(status=Product.STATUS_PUBLISHED)
            .select_related("score")
            .prefetch_related("additives")
            .order_by("id")
        ):
            payload = _normalize_json(build_product_payload(product, include_personal=False))
            current_ids.add(product.id)
            previous = previous_changes.get(product.id)
            changed = (
                previous is None
                or previous.change == OfflinePackChange.CHANGE_DELETE
                or previous.payload != payload
            )
            if changed:
                OfflinePackChange.objects.create(
                    pack=pack,
                    version=version,
                    product_id=product.id,
                    change=OfflinePackChange.CHANGE_UPSERT,
                    payload=payload,
                )
            product_count += 1
            if full_snapshot:
                snapshot_lines.append(json.dumps({"type": "product", "data": payload}))
        for product_id, previous in previous_changes.items():
            if product_id not in current_ids and previous.change != OfflinePackChange.CHANGE_DELETE:
                OfflinePackChange.objects.create(
                    pack=pack,
                    version=version,
                    product_id=product_id,
                    change=OfflinePackChange.CHANGE_DELETE,
                )
        data_key = ""
        size_bytes = 0
        checksum = ""
        if full_snapshot:
            lines = [_meta_line(pack, 0, version, True)] + snapshot_lines
            content = gzip.compress(("\n".join(lines) + "\n").encode("utf-8"))
            data_key = f"offline_packs/{pack.id}/{version}.jsonl.gz"
            save_bytes(data_key, content, content_type="application/gzip")
            size_bytes = len(content)
            checksum = hashlib.sha256(content).hexdigest()
        return OfflinePackVersion.objects.create(
            pack=pack,
            version=version,
            product_count=product_count,
            size_bytes=size_bytes,
            checksum_sha256=checksum,
            data_key=data_key,
        )


def _delta_bytes(pack, since: int, to_version: int) -> bytes:
    latest_by_product: dict = {}
    for change in OfflinePackChange.objects.filter(pack=pack, version__gt=since, version__lte=to_version).order_by("version", "created_at"):
        latest_by_product[change.product_id] = change
    lines = [_meta_line(pack, since, to_version, False)]
    for product_id, change in latest_by_product.items():
        if change.change == OfflinePackChange.CHANGE_DELETE:
            lines.append(json.dumps({"type": "delete", "product_id": str(product_id)}))
        else:
            lines.append(json.dumps({"type": "product", "data": change.payload}))
    return gzip.compress(("\n".join(lines) + "\n").encode("utf-8"))


def download_pack(pack: OfflinePack, since: int | None = None) -> dict:
    latest = OfflinePackVersion.objects.filter(pack=pack).order_by("-version").first()
    if latest is None:
        raise not_found("NOT_FOUND", "Nenhuma versão publicada para este pacote.")
    if since is None or since <= 0:
        if not latest.data_key:
            raise not_found("NOT_FOUND", "Snapshot completo indisponível.")
        content = read_bytes(latest.data_key)
        full = True
        to_version = latest.version
    elif since >= latest.version:
        content = gzip.compress((_meta_line(pack, since, latest.version, False) + "\n").encode("utf-8"))
        full = False
        to_version = latest.version
    else:
        content = _delta_bytes(pack, since, latest.version)
        full = False
        to_version = latest.version
    return {
        "content": content,
        "full": full,
        "version": to_version,
        "from_version": 0 if full else since,
        "filename": f"kume-{pack.slug}-v{to_version}{'' if full else f'-delta-from-{since}'}.jsonl.gz",
        "checksum_sha256": hashlib.sha256(content).hexdigest(),
    }
