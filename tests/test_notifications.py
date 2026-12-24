
from notifications.models import Device, Notification
from notifications.services import notify_user
from tests.helpers import client_for


def test_device_register_and_disable(auth_client, user, make_user, client_factory):
    missing = auth_client.post("/messenger/device", {"registration_id": "r1"}, format="json")
    assert missing.status_code == 400
    assert missing.json()["code"] == "VALIDATION_ERROR"

    invalid_type = auth_client.post(
        "/messenger/device", {"registration_id": "r1", "type": "windows", "device_id": "d1"}, format="json"
    )
    assert invalid_type.status_code == 400

    created = auth_client.post(
        "/messenger/device", {"registration_id": "r1", "type": "android", "device_id": "d1"}, format="json"
    )
    assert created.status_code == 201
    device = Device.objects.get(registration_id="r1")
    assert device.user_id == user.id
    assert device.active is True

    # Another user logging in on the same device transfers ownership
    other = make_user(name="Bia")
    other_client = client_for(other)
    transferred = other_client.post(
        "/messenger/device", {"registration_id": "r1", "type": "ios", "device_id": "d2"}, format="json"
    )
    assert transferred.status_code == 201
    device.refresh_from_db()
    assert device.user_id == other.id
    assert device.type == "ios"
    assert device.device_id == "d2"
    assert device.active is True

    disabled = other_client.post("/messenger/device/disable", {"device_id": "d2"}, format="json")
    assert disabled.status_code == 200
    assert disabled.json() == {"message": "device_disabled"}
    device.refresh_from_db()
    assert device.active is False

    # Disabling again is harmless; unknown device is 404
    assert other_client.post("/messenger/device/disable", {"device_id": "d2"}, format="json").status_code == 200
    unknown = other_client.post("/messenger/device/disable", {"device_id": "nope"}, format="json")
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "DEVICE_NOT_FOUND"
    assert other_client.post("/messenger/device/disable", {}, format="json").status_code == 400

    # Re-registering reactivates the device
    other_client.post("/messenger/device", {"registration_id": "r1", "type": "ios", "device_id": "d2"}, format="json")
    device.refresh_from_db()
    assert device.active is True


def test_notifications_inbox_and_read(auth_client, user):
    first, created = notify_user(user, type="submission_approved", title="Aprovado", body="Seu produto foi aprovado", data={"x": 1})
    assert created is True
    duplicate, created_again = notify_user(user, type="submission_approved", title="Aprovado", body="...", dedup_key=f"dup:{user.id}")
    same, created_same = notify_user(user, type="submission_approved", title="Duplicado", body="...", dedup_key=f"dup:{user.id}")
    assert created_again is True
    assert created_same is False
    assert same.id == duplicate.id
    assert Notification.objects.filter(user=user).count() == 2

    listing = auth_client.get("/messenger/notifications/")
    assert listing.status_code == 200
    body = listing.json()
    assert body["count"] == 2
    item = body["results"][0]
    assert set(["id", "type", "title", "body", "data", "read_at", "created_at"]).issubset(item.keys())
    assert item["read_at"] is None

    # Mark only one by id
    only_one = auth_client.post("/messenger/notifications/read/", {"ids": [str(first.id)]}, format="json")
    assert only_one.status_code == 200
    assert only_one.json()["updated"] == 1
    first.refresh_from_db()
    assert first.read_at is not None

    bad_ids = auth_client.post("/messenger/notifications/read/", {"ids": "not-a-list"}, format="json")
    assert bad_ids.status_code == 400
    bad_uuid = auth_client.post("/messenger/notifications/read/", {"ids": ["abc"]}, format="json")
    assert bad_uuid.status_code == 400

    # Mark remaining (no ids = all unread)
    all_read = auth_client.post("/messenger/notifications/read/", {}, format="json")
    assert all_read.status_code == 200
    assert all_read.json()["updated"] == 1
    assert Notification.objects.filter(user=user, read_at__isnull=True).count() == 0
    assert auth_client.post("/messenger/notifications/read/", {}, format="json").json()["updated"] == 0


def test_push_task_marks_invalid_token_inactive(auth_client, user, monkeypatch):
    auth_client.post(
        "/messenger/device", {"registration_id": "token-1", "type": "android", "device_id": "dev-1"}, format="json"
    )
    device = Device.objects.get(registration_id="token-1")
    calls = []

    def fake_send_push(registration_id, title, body, data=None):
        calls.append(registration_id)
        return {"ok": False, "invalid_token": True}

    monkeypatch.setattr("notifications.tasks.send_push", fake_send_push)
    notify_user(user, type="test", title="Olá", body="Mundo")
    assert calls == ["token-1"]
    device.refresh_from_db()
    assert device.active is False


def test_push_task_no_devices_and_success(auth_client, user, monkeypatch):
    result = notify_user(user, type="test", title="Sem device", body="...")
    assert result[1] is True

    auth_client.post(
        "/messenger/device", {"registration_id": "token-2", "type": "ios", "device_id": "dev-2"}, format="json"
    )
    sent = []
    monkeypatch.setattr(
        "notifications.tasks.send_push",
        lambda registration_id, title, body, data=None: sent.append((registration_id, title, body, data)) or {"ok": True},
    )
    notify_user(user, type="test", title="Com device", body="Corpo", data={"k": "v"})
    assert len(sent) == 1
    assert sent[0][0] == "token-2"
    assert sent[0][1] == "Com device"
    assert sent[0][3]["type"] == "test"
    assert sent[0][3]["k"] == "v"


def test_messenger_requires_auth(api):
    paths = [
        ("post", "/messenger/device"),
        ("post", "/messenger/device/disable"),
        ("get", "/messenger/notifications/"),
        ("post", "/messenger/notifications/read/"),
    ]
    for method, path in paths:
        response = getattr(api, method)(path, {}, format="json")
        assert response.status_code == 401, path
