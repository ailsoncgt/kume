from django.urls import path

from subscriptions import views

urlpatterns = [
    path("plans/", views.PlansView.as_view(), name="premium_plans"),
    path("verify/", views.VerifyView.as_view(), name="premium_verify"),
    path("restore/", views.RestoreView.as_view(), name="premium_restore"),
    path("entitlements/", views.EntitlementsView.as_view(), name="premium_entitlements"),
    path("webhooks/app-store/", views.AppleWebhookView.as_view(), name="premium_webhook_app_store"),
    path("webhooks/google-play/", views.GoogleWebhookView.as_view(), name="premium_webhook_google_play"),
]
