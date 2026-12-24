from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from core.exceptions import DomainError, validation_error
from core.tasks import enqueue
from notifications.models import Device, Notification


def register_device(user, *, registration_id, type, device_id):
    missing = {}
    if not registration_id:
        missing["registration_id"] = ["Este campo é obrigatório."]
    if not type:
        missing["type"] = ["Este campo é obrigatório."]
    if not device_id:
        missing["device_id"] = ["Este campo é obrigatório."]
    if missing:
        raise validation_error("Campos obrigatórios ausentes.", missing)
    if type not in {Device.TYPE_IOS, Device.TYPE_ANDROID, Device.TYPE_WEB}:
        raise validation_error("Tipo de dispositivo inválido.", {"type": ["Use ios, android ou web."]})
    registration_id = str(registration_id).strip()[:255]
    device_id = str(device_id).strip()[:128]
    with transaction.atomic():
        device = Device.objects.select_for_update().filter(registration_id=registration_id).first()
        created = device is None
        if device is None:
            device = Device(
                user=user,
                registration_id=registration_id,
                type=type,
                device_id=device_id,
                active=True,
            )
        else:
            device.user = user
            device.type = type
            device.device_id = device_id
            device.active = True
            device.last_seen_at = timezone.now()
        device.save()
    return device, created


def disable_device(user, device_id: str) -> int:
    if not device_id:
        raise validation_error("`device_id` obrigatório.", {"device_id": ["Este campo é obrigatório."]})
    updated = Device.objects.filter(user=user, device_id=str(device_id), active=True).update(
        active=False,
        updated_at=timezone.now(),
    )
    if updated == 0:
        if not Device.objects.filter(user=user, device_id=str(device_id)).exists():
            raise DomainError("Dispositivo não encontrado.", code="DEVICE_NOT_FOUND", status_code=404)
    return updated


def notify_user(user, *, type: str, title: str, body: str = "", data: dict | None = None, dedup_key: str | None = None, push: bool = True):
    if dedup_key:
        existing = Notification.objects.filter(dedup_key=dedup_key).first()
        if existing is not None:
            return existing, False
    notification = Notification.objects.create(
        user=user,
        type=type,
        title=title,
        body=body,
        data=data or {},
        dedup_key=dedup_key,
    )
    if push:
        from notifications.tasks import send_push_notification

        enqueue(send_push_notification, str(notification.id))
    return notification, True


def notify_users(users, *, type: str, title: str, body: str = "", data: dict | None = None, dedup_key_prefix: str | None = None, push: bool = True) -> list:
    created = []
    seen = set()
    for user in users:
        if user.pk in seen:
            continue
        seen.add(user.pk)
        dedup_key = f"{dedup_key_prefix}:{user.pk}" if dedup_key_prefix else None
        notification, was_created = notify_user(
            user, type=type, title=title, body=body, data=data, dedup_key=dedup_key, push=push
        )
        if was_created:
            created.append(notification)
    return created


def serialize_notification(notification: Notification) -> dict:
    return {
        "id": str(notification.id),
        "type": notification.type,
        "title": notification.title,
        "body": notification.body,
        "data": notification.data,
        "read_at": notification.read_at,
        "created_at": notification.created_at,
    }
