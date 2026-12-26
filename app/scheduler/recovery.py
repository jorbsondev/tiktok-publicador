"""Recuperação de operações interrompidas por queda do worker."""
import logging

from sqlalchemy import select

from app.database.models import PostStatus as S
from app.database.models import ScheduledPost
from app.services.publishing_service import PublishingService
from app.utils.datetime_utils import utcnow

logger = logging.getLogger(__name__)


def recover_interrupted(service: PublishingService) -> int:
    """Trata envios sem publish_id cuja concessão venceu.

    READY vencido é retomado por claim_due, e quem tem publish_id é resolvido pela consulta de status.
    """
    count = 0
    with service.sessions.begin() as db:
        for post in db.scalars(select(ScheduledPost).where(
                ScheduledPost.status == S.PROCESSING, ScheduledPost.publish_id.is_(None),
                ScheduledPost.lease_until < utcnow()).with_for_update(skip_locked=True)):
            count += 1
            if post.transfer_method == "FILE_UPLOAD":
                service._retry_or_fail(db, post, "O sistema reiniciou antes do envio do arquivo.")
            else:
                service._manual(db, post, "O sistema reiniciou durante o pedido de envio e o resultado é desconhecido. "
                                          "Confira no aplicativo do TikTok.", unknown=True)
    if count:
        logger.warning("Operações interrompidas tratadas", extra={"count": count})
    return count
