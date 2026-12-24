from celery import shared_task
from django.utils import timezone

from gamification.models import LeagueWeek


@shared_task
def finalize_league_week():
    """Close league weeks whose end_at has passed."""
    now = timezone.now()
    updated = LeagueWeek.objects.filter(status=LeagueWeek.STATUS_OPEN, end_at__lte=now).update(
        status=LeagueWeek.STATUS_CLOSED,
        updated_at=now,
    )
    return {"closed": updated}
