import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, utcnow

if TYPE_CHECKING:
    from .scheduled_post import ScheduledPost


class PublicationLog(IdMixin, Base):
    __tablename__ = "publication_logs"
    post_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scheduled_posts.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text, default="")
    # "metadata" é reservado no SQLAlchemy; a coluna mantém o nome pedido.
    details: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now(), index=True)
    post: Mapped["ScheduledPost"] = relationship(back_populates="logs")
