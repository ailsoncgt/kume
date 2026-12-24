from django.urls import path

from family import views

urlpatterns = [
    path("", views.FamilyListCreateView.as_view(), name="premium_family"),
    path("<uuid:member_id>/", views.FamilyDetailView.as_view(), name="premium_family_detail"),
]
