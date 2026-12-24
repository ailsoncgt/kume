from rest_framework.views import APIView

from accounts.permissions import IsRegisteredUser
from core.pagination import StandardPagination
from ledger import services


class LedgerPagination(StandardPagination):
    def get_paginated_response(self, data):
        response = super().get_paginated_response(data)
        response.data["total_points"] = services.get_balance(self.request.user)
        return response


class LedgerHistoryView(APIView):
    permission_classes = [IsRegisteredUser]

    def get(self, request, *args, **kwargs):
        queryset = services.history_queryset(request.user)
        paginator = LedgerPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [services.serialize_entry(entry) for entry in page]
        return paginator.get_paginated_response(items)
