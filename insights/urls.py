from django.urls import path

from insights import views

urlpatterns = [
    path("", views.InsightsView.as_view(), name="premium_insights"),
]
