from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, IdMixin, TimestampMixin


class ConnectionStatus(StrEnum):
    CONNECTED = "CONNECTED"
    EXPIRED = "EXPIRED"
    DISCONNECTED = "DISCONNECTED"


class TikTokAccount(IdMixin, TimestampMixin, Base):
    __tablename__ = "tiktok_accounts"
    __table_args__ = (
        CheckConstraint("connection_status IN ('CONNECTED', 'EXPIRED', 'DISCONNECTED')", name="connection_status"),
        # O sistema administra uma única conta conectada.
        Index("uq_tiktok_accounts_single_connected", "connection_status", unique=True,
              postgresql_where=text("connection_status = 'CONNECTED'")),
    )
    open_id: Mapped[str] = mapped_column(String(128), unique=True)
    username: Mapped[str | None] = mapped_column(String(128))
    nickname: Mapped[str | None] = mapped_column(String(255))
    avatar_url: Mapped[str | None] = mapped_column(Text)
    scopes: Mapped[str] = mapped_column(Text, default="")
    access_token_encrypted: Mapped[str | None] = mapped_column(Text)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text)
    access_token_expires_at: Mapped[datetime | None]
    refresh_token_expires_at: Mapped[datetime | None]
    connection_status: Mapped[str] = mapped_column(String(16), default=ConnectionStatus.DISCONNECTED)

    @property
    def scope_list(self) -> list[str]:
        return [s for s in self.scopes.split(",") if s]
