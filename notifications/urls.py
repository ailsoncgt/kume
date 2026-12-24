from django.urls import path

from notifications import views

urlpatterns = [
    path("device", views.DeviceView.as_view(), name="messenger_device"),
    path("device/disable", views.DisableDeviceView.as_view(), name="messenger_device_disable"),
    path("notifications/", views.NotificationListView.as_view(), name="messenger_notifications"),
    path("notifications/read/", views.NotificationReadView.as_view(), name="messenger_notifications_read"),
]
