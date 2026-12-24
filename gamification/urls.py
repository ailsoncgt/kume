from django.urls import path

from gamification import views

urlpatterns = [
    path("me/", views.GamificationMeView.as_view(), name="gamification_me"),
    path("badges/", views.BadgesView.as_view(), name="gamification_badges"),
    path("league/", views.LeagueView.as_view(), name="gamification_league"),
    path("rules/", views.RulesView.as_view(), name="gamification_rules"),
]
