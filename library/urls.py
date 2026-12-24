from django.urls import path

from library import views

urlpatterns = [
    path("history/", views.HistoryView.as_view(), name="history"),
    path("history/<uuid:item_id>/", views.HistoryDetailView.as_view(), name="history_detail"),
    path("favorites/", views.FavoritesView.as_view(), name="favorites"),
    path("favorites/<uuid:product_id>/", views.FavoriteDetailView.as_view(), name="favorite_detail"),
    path("shopping-list/", views.ShoppingListView.as_view(), name="shopping_list"),
    path("shopping-list/<uuid:item_id>/", views.ShoppingListDetailView.as_view(), name="shopping_list_detail"),
]
