from django.urls import path

from content import views

urlpatterns = [
    path("config/", views.ConfigView.as_view(), name="core_config"),
    path("onboarding/questions/", views.OnboardingQuestionsView.as_view(), name="core_onboarding_questions"),
    path("onboarding/profile-preview/", views.ProfilePreviewView.as_view(), name="core_profile_preview"),
    path("categories/", views.CategoriesView.as_view(), name="core_categories"),
    path("methodology/", views.MethodologyView.as_view(), name="core_methodology"),
]
