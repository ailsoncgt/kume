from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from core.views import HealthCheckView
from family.views import ProductFamilyView
from gamification.views import PublicProfileView

handler404 = "core.views.not_found_handler"
handler500 = "core.views.server_error"

urlpatterns = [
    path("health", HealthCheckView.as_view(), name="health"),
    path("staff-admin/", admin.site.urls),
    path("users/public/<str:handle>/", PublicProfileView.as_view(), name="users_public_profile"),
    path("users/", include("accounts.urls")),
    path("core/", include("content.urls")),
    path("products/<uuid:product_id>/family/", ProductFamilyView.as_view(), name="product_family"),
    path("products/", include("catalog.urls")),
    path("share/", include("sharing.urls")),
    path("premium/family/", include("family.urls")),
    path("premium/insights/", include("insights.urls")),
    path("premium/offline/", include("offline.urls")),
    path("premium/", include("subscriptions.urls")),
    path("ledger/", include("ledger.urls")),
    path("messenger/", include("notifications.urls")),
    path("admin/", include("backoffice.urls")),
    path("", include("library.urls")),
    path("", include("contributions.urls")),
    path("gamification/", include("gamification.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
