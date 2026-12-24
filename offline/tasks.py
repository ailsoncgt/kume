from celery import shared_task

from offline.models import OfflinePack
from offline.services import build_pack_release


@shared_task
def build_pack_release_task(pack_id):
    pack = OfflinePack.objects.filter(pk=pack_id).first()
    if pack is None:
        return {"built": False, "reason": "pack_not_found"}
    version = build_pack_release(pack)
    return {"built": True, "pack_id": str(pack.id), "version": version.version, "product_count": version.product_count}
