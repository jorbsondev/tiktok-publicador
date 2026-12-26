from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin

if TYPE_CHECKING:
    from .scheduled_post import ScheduledPost


class Video(IdMixin, TimestampMixin, Base):
    __tablename__ = "videos"
    filename: Mapped[str] = mapped_column(String(255))
    stored_filename: Mapped[str] = mapped_column(String(255), unique=True)
    storage_path: Mapped[str] = mapped_column(Text)
    thumbnail_path: Mapped[str | None] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(String(64))
    file_size: Mapped[int] = mapped_column(BigInteger)
    duration: Mapped[float]
    width: Mapped[int]
    height: Mapped[int]
    codec: Mapped[str] = mapped_column(String(32))
    fps: Mapped[float]
    # Motivos pelos quais a API do TikTok recusaria o arquivo. Vazio = apto.
    validation_issues: Mapped[list[str]] = mapped_column(JSONB, default=list)
    posts: Mapped[list["ScheduledPost"]] = relationship(back_populates="video")
