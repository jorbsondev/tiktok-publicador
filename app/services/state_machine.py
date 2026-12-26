"""Transições válidas. Toda mudança de estado passa por aqui e gera log."""
from sqlalchemy.orm import Session

from app.database.models import PostStatus as S
from app.database.models import PublicationLog, ScheduledPost
from app.services.errors import DomainError
from app.utils.datetime_utils import utcnow

TRANSITIONS: dict[S, set[S]] = {
    S.DRAFT: {S.SCHEDULED, S.CANCELLED},
    S.SCHEDULED: {S.DRAFT, S.READY, S.CANCELLED},
    S.READY: {S.SCHEDULED, S.PROCESSING, S.RETRY_PENDING, S.MANUAL_ACTION_REQUIRED, S.FAILED},
    S.PROCESSING: {S.PUBLISHING, S.UPLOADED_TO_INBOX, S.PUBLISHED, S.RETRY_PENDING,
                   S.MANUAL_ACTION_REQUIRED, S.FAILED},
    S.PUBLISHING: {S.PUBLISHED, S.RETRY_PENDING, S.MANUAL_ACTION_REQUIRED, S.FAILED},
    S.RETRY_PENDING: {S.READY, S.SCHEDULED, S.DRAFT, S.CANCELLED},
    S.FAILED: {S.SCHEDULED, S.DRAFT, S.RETRY_PENDING, S.CANCELLED},
    # PROCESSING: o usuário pediu para consultar de novo um publish_id já existente.
    S.MANUAL_ACTION_REQUIRED: {S.SCHEDULED, S.DRAFT, S.PROCESSING, S.CANCELLED},
    S.UPLOADED_TO_INBOX: set(),
    S.PUBLISHED: set(),
    S.CANCELLED: set(),
}

LABELS = {
    S.DRAFT: "Rascunho", S.SCHEDULED: "Agendado", S.READY: "Pronto",
    S.PROCESSING: "Processando", S.PUBLISHING: "Publicando",
    S.UPLOADED_TO_INBOX: "Na caixa de entrada", S.PUBLISHED: "Publicado", S.FAILED: "Falhou",
    S.CANCELLED: "Cancelado", S.MANUAL_ACTION_REQUIRED: "Ação manual", S.RETRY_PENDING: "Nova tentativa",
}
EDITABLE = {S.DRAFT, S.SCHEDULED, S.FAILED, S.MANUAL_ACTION_REQUIRED, S.RETRY_PENDING}
IN_FLIGHT = {S.READY, S.PROCESSING, S.PUBLISHING}
QUEUE = {S.DRAFT, S.SCHEDULED, S.READY, S.PROCESSING, S.PUBLISHING, S.RETRY_PENDING, S.MANUAL_ACTION_REQUIRED}


def log(db: Session, post: ScheduledPost, event: str, message: str = "", **details) -> None:
    db.add(PublicationLog(post_id=post.id, event=event, message=message, details=details, created_at=utcnow()))


def transition(db: Session, post: ScheduledPost, new: S, event: str, message: str = "", **details) -> None:
    old = S(post.status)
    if new not in TRANSITIONS[old]:
        raise DomainError(f"Não é possível passar de “{LABELS[old]}” para “{LABELS[new]}”.")
    post.status = new
    log(db, post, event, message, de=old.value, para=new.value, **details)
