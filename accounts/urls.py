from django.urls import path

from accounts import views

urlpatterns = [
    path("", views.UserView.as_view(), name="users"),
    path("login/", views.LoginView.as_view(), name="user_login"),
    path("profile-photo", views.ProfilePhotoView.as_view(), name="user_profile_photo"),
    path("profile/", views.UserProfileView.as_view(), name="user_profile"),
    path("settings/", views.UserSettingsView.as_view(), name="user_settings"),
    path("delete", views.DeleteUserView.as_view(), name="user_delete"),
]
