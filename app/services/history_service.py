from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database.models import PostStatus, PublicationLog, PublishingMode, ScheduledPost, Video
from app.services.state_machine import QUEUE
from app.utils.datetime_utils import day_bounds, utcnow

GROUPS = {
    "direct": ("Direct Post", ScheduledPost.publishing_mode == PublishingMode.DIRECT_POST),
    "drafts": ("Rascunhos enviados", ScheduledPost.status == PostStatus.UPLOADED_TO_INBOX),
    "manual": ("Operações manuais", ScheduledPost.publishing_mode == PublishingMode.MANUAL),
    "failures": ("Falhas", or_(ScheduledPost.status == PostStatus.FAILED, ScheduledPost.outcome_unknown)),
}
PAGE = 50


def search(db: Session, tz: str, start: date | None = None, end: date | None = None,
           status: str | None = None, group: str | None = None, page: int = 1) -> tuple[list[ScheduledPost], bool]:
    when = func.coalesce(ScheduledPost.scheduled_at, ScheduledPost.created_at)
    stmt = select(ScheduledPost).options(joinedload(ScheduledPost.video)).order_by(when.desc(), ScheduledPost.id)
    if start:
        stmt = stmt.where(when >= day_bounds(start, tz)[0])
    if end:
        stmt = stmt.where(when < day_bounds(end, tz)[1])
    if status:
        stmt = stmt.where(ScheduledPost.status == status)
    if group in GROUPS:
        stmt = stmt.where(GROUPS[group][1])
    rows = list(db.scalars(stmt.offset((page - 1) * PAGE).limit(PAGE + 1)))
    return rows[:PAGE], len(rows) > PAGE


def pending_action():
    return (ScheduledPost.status == PostStatus.MANUAL_ACTION_REQUIRED) & ScheduledPost.manual_done_at.is_(None)


def alerts(db: Session) -> list[ScheduledPost]:
    """Falhas e ações que dependem do usuário."""
    return list(db.scalars(
        select(ScheduledPost).options(joinedload(ScheduledPost.video))
        .where(or_(ScheduledPost.status == PostStatus.FAILED, pending_action()))
        .order_by(ScheduledPost.updated_at.desc()).limit(20)))


def alert_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(ScheduledPost).where(
        or_(ScheduledPost.status == PostStatus.FAILED, pending_action())))


@dataclass
class Dashboard:
    videos: int
    queued: int
    published: int
    inbox: int
    failed: int
    next_post: ScheduledPost | None
    recent: list[PublicationLog]
    alerts: list[ScheduledPost]


def dashboard(db: Session) -> Dashboard:
    by_status = dict(db.execute(select(ScheduledPost.status, func.count()).group_by(ScheduledPost.status)).all())
    done = db.scalar(select(func.count()).where(ScheduledPost.manual_done_at.is_not(None)))
    return Dashboard(
        videos=db.scalar(select(func.count()).select_from(Video)),
        queued=sum(by_status.get(s, 0) for s in QUEUE) - done,
        published=by_status.get(PostStatus.PUBLISHED, 0),
        inbox=by_status.get(PostStatus.UPLOADED_TO_INBOX, 0),
        failed=by_status.get(PostStatus.FAILED, 0),
        next_post=db.scalar(
            select(ScheduledPost).options(joinedload(ScheduledPost.video))
            .where(ScheduledPost.status == PostStatus.SCHEDULED, ScheduledPost.scheduled_at > utcnow())
            .order_by(ScheduledPost.scheduled_at).limit(1)),
        recent=list(db.scalars(
            select(PublicationLog).options(joinedload(PublicationLog.post))
            .order_by(PublicationLog.created_at.desc()).limit(8))),
        alerts=alerts(db),
    )
