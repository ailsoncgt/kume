from django.urls import path

from backoffice import views

urlpatterns = [
    path("requests/", views.AdminRequestsView.as_view(), name="admin_requests"),
    path("submissions/<uuid:submission_id>/approve/", views.AdminSubmissionApproveView.as_view(), name="admin_submission_approve"),
    path("submissions/<uuid:submission_id>/reject/", views.AdminSubmissionRejectView.as_view(), name="admin_submission_reject"),
    path("submissions/<uuid:submission_id>/", views.AdminSubmissionDetailView.as_view(), name="admin_submission_detail"),
    path("products/<uuid:product_id>/", views.AdminProductPatchView.as_view(), name="admin_product_patch"),
    path("users/<uuid:user_id>/sanction/", views.AdminSanctionView.as_view(), name="admin_user_sanction"),
]
