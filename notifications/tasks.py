from celery import shared_task

from integrations.firebase.messaging import send_push
from notifications.models import Device, Notification


@shared_task
def send_push_notification(notification_id):
    notification = Notification.objects.filter(pk=notification_id).select_related("user").first()
    if notification is None:
        return {"sent": 0, "reason": "not_found"}
    devices = list(Device.objects.filter(user=notification.user, active=True))
    if not devices:
        return {"sent": 0, "reason": "no_devices"}
    payload = dict(notification.data or {})
    payload["notification_id"] = str(notification.id)
    payload["type"] = notification.type
    sent = 0
    invalid = 0
    for device in devices:
        result = send_push(device.registration_id, notification.title, notification.body, payload)
        if result.get("ok"):
            sent += 1
        elif result.get("invalid_token"):
            Device.objects.filter(pk=device.pk).update(active=False)
            invalid += 1
    return {"sent": sent, "invalid": invalid}
