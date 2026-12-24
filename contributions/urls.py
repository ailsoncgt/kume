from django.urls import path

from contributions import views

urlpatterns = [
    path("requests/", views.RequestCreateView.as_view(), name="requests"),
    path("requests/<str:ean>/subscribe/", views.RequestSubscribeView.as_view(), name="request_subscribe"),
    path("submissions/upload-url/", views.UploadUrlView.as_view(), name="submission_upload_url"),
    path("submissions/upload-local/<uuid:ticket_id>/", views.local_upload_view, name="submission_local_upload"),
    path("submissions/corrections/", views.CorrectionsView.as_view(), name="submission_corrections"),
    path("submissions/", views.SubmissionView.as_view(), name="submissions"),
    path("gamification/review/queue/", views.ReviewQueueView.as_view(), name="gamification_review_queue"),
    path("gamification/review/<uuid:submission_id>/", views.ReviewDecisionView.as_view(), name="gamification_review_decision"),
]
