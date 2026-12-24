from celery import shared_task

from profiles import catalog as C
from profiles.models import ProfileIdentity
from profiles.services import recalculate_identity


@shared_task
def recalculate_all_profiles(version: str | None = None, force: bool = False):
    """Recalculate persisted identities with the current Perfis version.

    By default only identities stored with an older `version` are touched.
    Set `force=True` to recompute every identity. Idempotent.
    """
    target_version = version or C.PROFILES_VERSION
    queryset = ProfileIdentity.objects.all()
    if not force:
        queryset = queryset.exclude(version=target_version)
    recalculated = 0
    for identity in queryset.iterator():
        recalculate_identity(identity, version=target_version)
        recalculated += 1
    return {"recalculated": recalculated, "version": target_version}
