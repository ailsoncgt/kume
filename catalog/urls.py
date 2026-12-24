from django.urls import path

from catalog import views

urlpatterns = [
    path("barcode/<str:ean>/", views.BarcodeView.as_view(), name="product_barcode"),
    path("barcode/<str:ean>/for-you/", views.ForYouAnonView.as_view(), name="product_barcode_for_you"),
    path("compare/", views.CompareView.as_view(), name="products_compare"),
    path("search/", views.SearchView.as_view(), name="products_search"),
    path("additives/<str:code>/", views.AdditiveDetailView.as_view(), name="product_additive_detail"),
    path("<uuid:product_id>/", views.ProductDetailView.as_view(), name="product_detail"),
    path("<uuid:product_id>/ingredients/", views.ProductIngredientsView.as_view(), name="product_ingredients"),
    path("<uuid:product_id>/alternatives/", views.AlternativesView.as_view(), name="product_alternatives"),
]
