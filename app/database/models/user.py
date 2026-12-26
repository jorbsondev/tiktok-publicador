import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, IdMixin, TimestampMixin


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)


class UserSession(IdMixin, TimestampMixin, Base):
    """Sessão no servidor: o cookie leva só o token, e o banco guarda só o hash dele."""
    __tablename__ = "user_sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    oauth_state: Mapped[str | None] = mapped_column(String(128))
    oauth_state_expires_at: Mapped[datetime | None]
    flash: Mapped[str | None] = mapped_column(Text)
    user: Mapped[User] = relationship()
