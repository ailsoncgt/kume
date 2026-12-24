import base64
import io
from urllib.parse import quote

import pytest
from botocore.exceptions import ClientError
from django.conf import settings as django_settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from accounts.services import save_profile_photo
from contributions.models import Submission
from integrations import storage
from integrations.storage import (
    delete_object,
    media_url,
    object_exists,
    publish_object,
    read_bytes,
    save_bytes,
    save_file,
)
from kume.observability import init_sentry
from offline.models import OfflinePack
from offline.services import build_pack_release, download_pack
from tests.helpers import client_for, create_user

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.puts = []
        self.deletes = []
        self.copies = []
        self.presigned = []

    def put_object(self, **kwargs):
        self.puts.append(kwargs)
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = {
            "Body": kwargs["Body"],
            "ContentType": kwargs.get("ContentType"),
        }

    def upload_fileobj(self, fileobj, bucket, key, ExtraArgs=None):
        content = fileobj.read()
        self.objects[(bucket, key)] = {
            "Body": content,
            "ContentType": (ExtraArgs or {}).get("ContentType"),
        }

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError(
                {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                "HeadObject",
            )
        return {}

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)]["Body"])}

    def delete_object(self, Bucket, Key):
        self.deletes.append((Bucket, Key))
        self.objects.pop((Bucket, Key), None)

    def copy_object(self, Bucket, Key, CopySource):
        source = self.objects[(CopySource["Bucket"], CopySource["Key"])]
        self.objects[(Bucket, Key)] = dict(source)
        self.copies.append((CopySource["Bucket"], CopySource["Key"], Bucket, Key))

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.presigned.append((operation, Params, ExpiresIn))
        return f"https://signed.example/{Params['Bucket']}/{Params['Key']}?expires={ExpiresIn}"


@pytest.fixture
def s3(settings, monkeypatch):
    settings.STORAGE_BACKEND = "s3"
    settings.AWS_STORAGE_BUCKET_NAME = "kume-private"
    settings.AWS_PUBLIC_BUCKET_NAME = "kume-public"
    settings.AWS_PUBLIC_BASE_URL = ""
    settings.AWS_S3_REGION_NAME = "us-east-1"
    settings.AWS_SIGNED_URL_TTL_SECONDS = 321
    fake = FakeS3()
    monkeypatch.setattr(storage, "_get_s3_client", lambda: fake)
    return fake


def test_s3_private_and_public_objects_and_urls(s3, settings):
    assert save_bytes("submissions/u1/front", b"raw", content_type="image/png") == "submissions/u1/front"
    assert ("kume-private", "submissions/u1/front") in s3.objects
    assert s3.objects[("kume-private", "submissions/u1/front")]["ContentType"] == "image/png"
    assert object_exists("submissions/u1/front") is True
    assert object_exists("submissions/missing") is False
    assert read_bytes("submissions/u1/front") == b"raw"
    assert media_url("submissions/u1/front") == "https://signed.example/kume-private/submissions/u1/front?expires=321"
    assert s3.presigned[-1] == (
        "get_object",
        {"Bucket": "kume-private", "Key": "submissions/u1/front"},
        321,
    )

    assert save_bytes("profile_photos/a.png", b"img", public=True, content_type="image/png") == "profile_photos/a.png"
    assert ("kume-public", "profile_photos/a.png") in s3.objects
    assert media_url("profile_photos/a.png", public=True) == (
        "https://kume-public.s3.us-east-1.amazonaws.com/profile_photos/a.png"
    )

    settings.AWS_PUBLIC_BASE_URL = "https://cdn.kume.app/"
    assert media_url("profile_photos/a b.png", public=True) == (
        f"https://cdn.kume.app/{quote('profile_photos/a b.png', safe='/')}"
    )

    assert media_url("", None) is None
    with pytest.raises(FileNotFoundError):
        read_bytes("submissions/missing")

    delete_object("submissions/u1/front")
    delete_object("submissions/u1/front")
    assert object_exists("submissions/u1/front") is False
    assert ("kume-private", "submissions/u1/front") in s3.deletes


def test_s3_save_file_and_publish_copy(s3):
    upload = SimpleUploadedFile("photo.bin", b"file-bytes", content_type="image/jpeg")
    assert save_file("uploads/photo.bin", upload) == "uploads/photo.bin"
    assert s3.objects[("kume-private", "uploads/photo.bin")]["Body"] == b"file-bytes"
    assert s3.objects[("kume-private", "uploads/photo.bin")]["ContentType"] == "image/jpeg"

    public_key = publish_object("uploads/photo.bin", public_key="products/789/photo.bin")
    assert public_key == "products/789/photo.bin"
    assert s3.copies == [("kume-private", "uploads/photo.bin", "kume-public", "products/789/photo.bin")]
    assert read_bytes("products/789/photo.bin", public=True) == b"file-bytes"
    assert media_url("products/789/photo.bin", public=True) == (
        "https://kume-public.s3.us-east-1.amazonaws.com/products/789/photo.bin"
    )


def test_s3_without_public_bucket_falls_back_to_private_and_presigned(s3, settings):
    settings.AWS_PUBLIC_BUCKET_NAME = ""
    assert save_bytes("profile_photos/a.png", b"img", public=True) == "profile_photos/a.png"
    assert ("kume-private", "profile_photos/a.png") in s3.objects
    assert publish_object("profile_photos/a.png", public_key="products/a.png") == "profile_photos/a.png"
    assert s3.copies == []
    url = media_url("profile_photos/a.png", public=True)
    assert url.startswith("https://signed.example/kume-private/profile_photos/a.png")
    assert object_exists("profile_photos/a.png", public=True) is True
    delete_object("profile_photos/a.png", public=True)
    assert object_exists("profile_photos/a.png", public=True) is False


def test_s3_missing_bucket_configuration_fails_fast(settings):
    settings.STORAGE_BACKEND = "s3"
    settings.AWS_STORAGE_BUCKET_NAME = ""
    settings.AWS_PUBLIC_BUCKET_NAME = ""
    with pytest.raises(ImproperlyConfigured):
        save_bytes("uploads/a.bin", b"x")
    with pytest.raises(ImproperlyConfigured):
        media_url("uploads/a.bin")


def test_local_publish_object_copies_file(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    save_bytes("uploads/a.bin", b"abc")
    public_key = publish_object("uploads/a.bin", public_key="products/a.bin")
    assert public_key == "products/a.bin"
    assert read_bytes("products/a.bin") == b"abc"
    assert media_url(public_key, public=True) == "/media/products/a.bin"
    assert read_bytes("uploads/a.bin") == b"abc"
    with pytest.raises(FileNotFoundError):
        publish_object("uploads/missing.bin")


def test_profile_photo_uses_public_bucket_and_replaces_old_object(s3, user):
    key = save_profile_photo(user, PNG_1X1, "image/png")
    user.refresh_from_db()
    assert user.profile_photo == key
    assert ("kume-public", key) in s3.objects
    assert s3.objects[("kume-public", key)]["ContentType"] == "image/png"
    assert media_url(key, public=True).startswith("https://kume-public.s3.us-east-1.amazonaws.com/profile_photos/")

    second_key = save_profile_photo(user, PNG_1X1, "image/png")
    user.refresh_from_db()
    assert user.profile_photo == second_key
    assert ("kume-public", key) not in s3.objects
    assert ("kume-public", second_key) in s3.objects


def test_submission_upload_private_flow_and_public_product_publish(s3):
    user = create_user()
    auth_client = client_for(user)
    response = auth_client.post(
        "/submissions/upload-url/",
        {"barcode": "7890000000900", "photos": [{"kind": "front", "content_type": "image/png"}]},
        format="json",
    )
    assert response.status_code == 201
    ticket = response.json()["tickets"][0]
    path = "/submissions/upload-local/" + ticket["id"] + "/"
    assert auth_client.put(path, data=b"photo-bytes", content_type="image/png").status_code == 200
    assert ("kume-private", ticket["object_key"]) in s3.objects
    assert s3.objects[("kume-private", ticket["object_key"])]["Body"] == b"photo-bytes"

    created = auth_client.post(
        "/submissions/",
        {"barcode": "7890000000900", "photos": [{"kind": "front", "object_key": ticket["object_key"]}]},
        format="json",
    )
    assert created.status_code == 201, created.content
    submission_id = created.json()["id"]
    assert created.json()["photos"][0]["url"].startswith("https://signed.example/kume-private/")
    submission = Submission.objects.get(pk=submission_id)
    assert submission.status == Submission.STATUS_IN_REVIEW

    staff = create_user(name="Staff", is_staff=True)
    approved = client_for(staff).post(f"/admin/submissions/{submission_id}/approve/", {}, format="json")
    assert approved.status_code == 200, approved.content
    from catalog.models import Product

    product = Product.objects.get(barcode="7890000000900")
    assert len(product.image_urls) == 1
    public_key = f"products/7890000000900/{submission.photos.get().id}/front"
    assert product.image_urls == [f"https://kume-public.s3.us-east-1.amazonaws.com/{public_key}"]
    assert ("kume-public", public_key) in s3.objects
    assert ("kume-private", ticket["object_key"]) in s3.objects


def test_offline_pack_snapshot_roundtrips_through_s3(s3):
    pack = OfflinePack.objects.create(slug="s3-pack", name="Pacote S3")
    version = build_pack_release(pack)
    assert version.data_key.startswith("offline_packs/")
    assert ("kume-private", version.data_key) in s3.objects
    result = download_pack(pack)
    assert result["content"].startswith(b"\x1f\x8b")
    assert result["filename"] == "kume-s3-pack-v1.jsonl.gz"

    delete_object(version.data_key)
    with pytest.raises(FileNotFoundError):
        download_pack(pack)


def test_celery_and_cache_share_kume_prefix():
    assert django_settings.VALKEY_KEY_PREFIX == "kume"
    assert django_settings.CELERY_BROKER_TRANSPORT_OPTIONS == {"global_keyprefix": "kume:"}
    assert django_settings.CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS == {"global_keyprefix": "kume:"}
    cache_options = django_settings.CACHES["default"]
    if cache_options["BACKEND"].endswith("LocMemCache"):
        assert "KEY_PREFIX" not in cache_options or str(cache_options["KEY_PREFIX"]).startswith("kume")
    else:
        assert str(cache_options["KEY_PREFIX"]).startswith("kume")


def test_health_check_middleware_accepts_alb_internal_host():
    with override_settings(ALLOWED_HOSTS=["api.kumeapp.com.br"]):
        response = Client().get("/health", HTTP_HOST="10.0.0.15")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"
        assert django_settings.HEALTH_CHECK_PATH == "/health"


def test_gunicorn_access_log_skips_health_checks(monkeypatch):
    from gunicorn.glogging import Logger as GunicornLogger

    from core.gunicorn_logger import KumeLogger, should_skip_access_log

    monkeypatch.delenv("HEALTH_CHECK_PATH", raising=False)
    assert should_skip_access_log({"PATH_INFO": "/health"}) is True
    assert should_skip_access_log({"PATH_INFO": "/health/"}) is True
    assert should_skip_access_log({"PATH_INFO": "/users/login/"}) is False

    monkeypatch.setenv("HEALTH_CHECK_PATH", "/ready")
    assert should_skip_access_log({"PATH_INFO": "/ready"}) is True
    assert should_skip_access_log({"PATH_INFO": "/health"}) is False

    calls = []
    monkeypatch.setattr(GunicornLogger, "access", lambda self, *args: calls.append(args))
    logger = object.__new__(KumeLogger)
    logger.access(None, None, {"PATH_INFO": "/ready"}, 0)
    assert calls == []
    logger.access(None, None, {"PATH_INFO": "/users/profile/"}, 0)
    assert len(calls) == 1


def test_init_sentry_optional_and_configures_integrations(monkeypatch):
    calls = []
    monkeypatch.setattr("sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    assert init_sentry("") is False
    assert calls == []

    assert init_sentry(
        "https://key@sentry.example/1",
        environment="staging",
        release="kume@1.0.0",
        traces_sample_rate=0.25,
    ) is True
    payload = calls[-1]
    assert payload["dsn"] == "https://key@sentry.example/1"
    assert payload["environment"] == "staging"
    assert payload["release"] == "kume@1.0.0"
    assert payload["traces_sample_rate"] == 0.25
    assert "send_default_pii" not in payload
    data_collection = payload["data_collection"]
    assert data_collection["user_info"] is False
    assert data_collection["http_bodies"] == []
    assert data_collection["graphql"] == {"document": False, "variables": False}
    assert data_collection["gen_ai"] == {"inputs": False, "outputs": False}
    assert data_collection["mcp"] == {"inputs": False, "outputs": False}
    assert data_collection["database_query_data"] is False
    assert data_collection["queues"] is False
    assert data_collection["stack_frame_variables"] == {"mode": "denylist"}
    assert data_collection["http_headers"]["request"]["mode"] == "denylist"
    assert data_collection["cookies"]["mode"] == "denylist"
    assert data_collection["url_query_params"]["mode"] == "denylist"
    assert len(payload["integrations"]) == 2

    assert init_sentry("https://key@sentry.example/1", traces_sample_rate=5) is True
    assert calls[-1]["traces_sample_rate"] == 1.0
    assert init_sentry("https://key@sentry.example/1", traces_sample_rate="bad") is True
    assert calls[-1]["traces_sample_rate"] == 0.0


def test_init_sentry_failure_is_non_fatal(monkeypatch):
    def fail(**kwargs):
        raise TypeError("Unknown option")

    monkeypatch.setattr("sentry_sdk.init", fail)
    assert init_sentry("https://key@sentry.example/1") is False
