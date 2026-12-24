from django.urls import path

from offline import views

urlpatterns = [
    path("manifest/", views.ManifestView.as_view(), name="premium_offline_manifest"),
    path("packs/<uuid:pack_id>/", views.PackDownloadView.as_view(), name="premium_offline_pack_download"),
]
