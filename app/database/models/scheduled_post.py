import re
import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from .publication_log import PublicationLog
    from .video import Video


class PostStatus(StrEnum):
    DRAFT = "DRAFT"
    SCHEDULED = "SCHEDULED"
    READY = "READY"
    PROCESSING = "PROCESSING"
    PUBLISHING = "PUBLISHING"
    UPLOADED_TO_INBOX = "UPLOADED_TO_INBOX"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    MANUAL_ACTION_REQUIRED = "MANUAL_ACTION_REQUIRED"
    RETRY_PENDING = "RETRY_PENDING"


class PublishingMode(StrEnum):
    DIRECT_POST = "DIRECT_POST"
    DRAFT_UPLOAD = "DRAFT_UPLOAD"
    MANUAL = "MANUAL"


def _in(col: str, enum) -> str:
    return f"{col} IN ({', '.join(repr(e.value) for e in enum)})"


class ScheduledPost(IdMixin, TimestampMixin, Base):
    __tablename__ = "scheduled_posts"
    __table_args__ = (
        CheckConstraint(_in("status", PostStatus), name="status"),
        CheckConstraint(_in("publishing_mode", PublishingMode), name="publishing_mode"),
        CheckConstraint("status IN ('DRAFT', 'CANCELLED') OR scheduled_at IS NOT NULL", name="scheduled_at"),
        # Só a publicação direta pode terminar como PUBLISHED.
        CheckConstraint("status <> 'PUBLISHED' OR publishing_mode = 'DIRECT_POST'", name="published_direct"),
        Index("ix_scheduled_posts_status_scheduled_at", "status", "scheduled_at"),
    )

    video_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("videos.id", ondelete="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(Text, default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    scheduled_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(32), default=PostStatus.DRAFT)
    publishing_mode: Mapped[str] = mapped_column(String(16), default=PublishingMode.MANUAL)

    # Escolhas explícitas do usuário; NULL = ainda não escolheu.
    privacy_level: Mapped[str | None] = mapped_column(String(64))
    disable_comment: Mapped[bool | None]
    disable_duet: Mapped[bool | None]
    disable_stitch: Mapped[bool | None]
    is_aigc: Mapped[bool] = mapped_column(default=False)
    commercial_content_disclosure: Mapped[bool] = mapped_column(default=False)
    brand_organic: Mapped[bool] = mapped_column(default=False)
    brand_content: Mapped[bool] = mapped_column(default=False)
    consent_at: Mapped[datetime | None]
    # Conta para a qual o consentimento foi dado.
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tiktok_accounts.id", ondelete="SET NULL"))

    publish_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    tiktok_post_ids: Mapped[list | None] = mapped_column(JSONB)
    transfer_method: Mapped[str | None] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    # Falso quando repetir a operação poderia duplicar ou é inútil.
    retry_safe: Mapped[bool] = mapped_column(default=False)
    # Não se sabe se o TikTok recebeu a operação: exige verificação antes de repetir.
    outcome_unknown: Mapped[bool] = mapped_column(default=False)

    # Controle do worker.
    lease_token: Mapped[uuid.UUID | None]
    lease_until: Mapped[datetime | None]
    next_attempt_at: Mapped[datetime | None]
    next_poll_at: Mapped[datetime | None]
    init_requested_at: Mapped[datetime | None]
    transfer_completed_at: Mapped[datetime | None]

    published_at: Mapped[datetime | None]
    # Informado pelo usuário no modo manual; não é confirmação da plataforma.
    manual_done_at: Mapped[datetime | None]

    video: Mapped["Video"] = relationship(back_populates="posts")
    logs: Mapped[list["PublicationLog"]] = relationship(
        back_populates="post", order_by="PublicationLog.created_at.desc()", cascade="all, delete-orphan")

    @property
    def hashtags(self) -> list[str]:
        return re.findall(r"(?<!\w)#\w+", self.caption or "")

    @property
    def mentions(self) -> list[str]:
        return re.findall(r"(?<!\w)@[\w.]+", self.caption or "")
