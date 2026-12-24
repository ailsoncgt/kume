"""Object storage adapter: local filesystem for dev/tests and S3 for production.

Private objects (submission photos, offline packs) go to `AWS_STORAGE_BUCKET_NAME`.
Public objects (profile photos, approved product images) go to
`AWS_PUBLIC_BUCKET_NAME` when configured (or are served through the public URL
`AWS_PUBLIC_BASE_URL`, e.g. CloudFront). Private downloads use short-lived
presigned URLs.
"""

from __future__ import annotations

import logging
import mimetypes
import shutil
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)


def _is_s3() -> bool:
    return str(getattr(settings, "STORAGE_BACKEND", "filesystem") or "filesystem").strip().lower() == "s3"


def _normalize_key(key) -> str:
    if not isinstance(key, str):
        raise ValueError("Chave de objeto inválida.")
    normalized = key.strip().lstrip("/")
    if not normalized:
        raise ValueError("Chave de objeto vazia.")
    if any(part in ("", ".", "..") for part in normalized.split("/")):
        raise ValueError("Caminho de objeto inválido.")
    return normalized


def _media_root() -> Path:
    return Path(settings.MEDIA_ROOT)


def _bucket_name(public: bool = False) -> str:
    if public and getattr(settings, "AWS_PUBLIC_BUCKET_NAME", ""):
        return settings.AWS_PUBLIC_BUCKET_NAME
    bucket = getattr(settings, "AWS_STORAGE_BUCKET_NAME", "")
    if not bucket:
        raise ImproperlyConfigured(
            "AWS_STORAGE_BUCKET_NAME precisa ser configurado quando STORAGE_BACKEND=s3."
        )
    return bucket


@lru_cache(maxsize=4)
def _build_s3_client(region: str, endpoint_url: str):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        region_name=region or None,
        endpoint_url=endpoint_url or None,
        config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}),
    )


def _get_s3_client():
    region = getattr(settings, "AWS_S3_REGION_NAME", "") or "us-east-1"
    endpoint_url = getattr(settings, "AWS_S3_ENDPOINT_URL", "") or ""
    return _build_s3_client(region, endpoint_url)


def open_object_stream(key: str, *, bucket: str | None = None, public: bool = False):
    """Open a streaming S3 object body for ingestion jobs (no local temp file)."""
    normalized = _normalize_key(key)
    resolved_bucket = bucket or _bucket_name(public)
    response = _get_s3_client().get_object(Bucket=resolved_bucket, Key=normalized)
    return response["Body"]


def _is_not_found(exc: Exception) -> bool:
    response = getattr(exc, "response", None) or {}
    code = str((response.get("Error") or {}).get("Code") or "")
    status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
    return code in {"404", "NoSuchKey", "NotFound"} or status == 404


def _content_type(key: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    guessed, _ = mimetypes.guess_type(key)
    return guessed or "application/octet-stream"


def object_path(key: str) -> Path:
    """Local filesystem path (filesystem backend only; keeps traversal protection)."""
    root = _media_root().resolve()
    target = (root / _normalize_key(key)).resolve()
    if root not in target.parents:
        raise ValueError("Caminho de objeto inválido.")
    return target


def save_bytes(key: str, content: bytes, *, public: bool = False, content_type: str | None = None) -> str:
    normalized = _normalize_key(key)
    if _is_s3():
        bucket = _bucket_name(public)
        _get_s3_client().put_object(
            Bucket=bucket,
            Key=normalized,
            Body=content,
            ContentType=_content_type(normalized, content_type),
        )
        return normalized

    target = object_path(normalized)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as handle:
        handle.write(content)
    return normalized


def save_file(key: str, uploaded_file, *, public: bool = False, content_type: str | None = None) -> str:
    normalized = _normalize_key(key)
    if _is_s3():
        bucket = _bucket_name(public)
        file_content_type = content_type or getattr(uploaded_file, "content_type", None)
        try:
            uploaded_file.seek(0)
        except Exception:
            pass
        _get_s3_client().upload_fileobj(
            uploaded_file,
            bucket,
            normalized,
            ExtraArgs={"ContentType": _content_type(normalized, file_content_type)},
        )
        return normalized

    target = object_path(normalized)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as handle:
        for chunk in uploaded_file.chunks():
            handle.write(chunk)
    return normalized


def object_exists(key: str, *, public: bool = False) -> bool:
    if not key:
        return False
    try:
        normalized = _normalize_key(key)
    except ValueError:
        return False
    if not _is_s3():
        try:
            return object_path(normalized).is_file()
        except ValueError:
            return False

    from botocore.exceptions import ClientError

    try:
        _get_s3_client().head_object(Bucket=_bucket_name(public), Key=normalized)
        return True
    except ClientError as exc:
        if _is_not_found(exc):
            return False
        raise


def read_bytes(key: str, *, public: bool = False) -> bytes:
    normalized = _normalize_key(key)
    if not _is_s3():
        path = object_path(normalized)
        if not path.is_file():
            raise FileNotFoundError(normalized)
        return path.read_bytes()

    from botocore.exceptions import ClientError

    try:
        response = _get_s3_client().get_object(Bucket=_bucket_name(public), Key=normalized)
    except ClientError as exc:
        if _is_not_found(exc):
            raise FileNotFoundError(normalized) from exc
        raise
    body = response["Body"]
    try:
        return body.read()
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()


def delete_object(key: str, *, public: bool = False) -> None:
    if not key:
        return
    try:
        normalized = _normalize_key(key)
    except ValueError:
        return
    if not _is_s3():
        try:
            path = object_path(normalized)
            if path.is_file():
                path.unlink()
        except ValueError:
            return
        return

    from botocore.exceptions import ClientError

    try:
        _get_s3_client().delete_object(Bucket=_bucket_name(public), Key=normalized)
    except ClientError as exc:
        logger.warning("Falha ao remover objeto S3 %s: %s", normalized, type(exc).__name__)


def publish_object(key: str, public_key: str | None = None) -> str:
    """Copy a private object to the public bucket (or local media tree)."""
    normalized = _normalize_key(key)
    destination = _normalize_key(public_key or normalized)
    if not _is_s3():
        source_path = object_path(normalized)
        if not source_path.is_file():
            raise FileNotFoundError(normalized)
        if destination == normalized:
            return destination
        target = object_path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, target)
        return destination

    public_bucket = getattr(settings, "AWS_PUBLIC_BUCKET_NAME", "")
    if not public_bucket:
        return normalized
    source_bucket = _bucket_name(False)
    if public_bucket == source_bucket and destination == normalized:
        return destination
    _get_s3_client().copy_object(
        Bucket=public_bucket,
        Key=destination,
        CopySource={"Bucket": source_bucket, "Key": normalized},
    )
    return destination


def media_url(key: str, request=None, *, public: bool = False) -> str | None:
    if not key:
        return None
    try:
        normalized = _normalize_key(key)
    except ValueError:
        return None
    if not _is_s3():
        url = f"{settings.MEDIA_URL.rstrip('/')}/{normalized}"
        if request is not None:
            return request.build_absolute_uri(url)
        return url

    public_bucket = getattr(settings, "AWS_PUBLIC_BUCKET_NAME", "")
    if public and public_bucket:
        base_url = (getattr(settings, "AWS_PUBLIC_BASE_URL", "") or "").strip().rstrip("/")
        if not base_url:
            region = getattr(settings, "AWS_S3_REGION_NAME", "") or "us-east-1"
            base_url = f"https://{public_bucket}.s3.{region}.amazonaws.com"
        return f"{base_url}/{quote(normalized, safe='/')}"

    expires = int(getattr(settings, "AWS_SIGNED_URL_TTL_SECONDS", 600) or 600)
    return _get_s3_client().generate_presigned_url(
        "get_object",
        Params={"Bucket": _bucket_name(public), "Key": normalized},
        ExpiresIn=expires,
    )
