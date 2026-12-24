from django.urls import path

from sharing import views

urlpatterns = [
    path("products/<uuid:product_id>/og-image/", views.ShareOgImageView.as_view(), name="share_product_og_image"),
    path("products/<uuid:product_id>/", views.ShareProductView.as_view(), name="share_product"),
    path("barcode/<str:ean>/", views.ShareBarcodeView.as_view(), name="share_barcode"),
    path("events/", views.ShareEventView.as_view(), name="share_events"),
]
