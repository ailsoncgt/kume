from django.urls import path

from ledger import views

urlpatterns = [
    path("history/", views.LedgerHistoryView.as_view(), name="ledger_history"),
]
