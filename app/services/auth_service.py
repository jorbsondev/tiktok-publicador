from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.models import User, UserSession
from app.utils.datetime_utils import utcnow
from app.utils.security import hash_password, new_token, sha256, verify_password

MIN_PASSWORD = 12


def set_password(db: Session, username: str, password: str) -> User:
    username = username.strip().lower()
    if not username or len(username) > 64:
        raise ValueError("Informe um nome de usuário com até 64 caracteres.")
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"A senha precisa ter pelo menos {MIN_PASSWORD} caracteres.")
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(username=username, password_hash="")
        db.add(user)
    else:
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    user.password_hash = hash_password(password)
    db.commit()
    return user


def login(db: Session, username: str, password: str) -> str | None:
    """Devolve o token da nova sessão, ou None se as credenciais não conferem."""
    user = db.scalar(select(User).where(User.username == username.strip().lower()))
    if not verify_password(user.password_hash if user else None, password):
        return None
    token = new_token()
    db.execute(delete(UserSession).where(UserSession.expires_at < utcnow()))
    db.add(UserSession(
        user_id=user.id, token_hash=sha256(token), csrf_token=new_token(),
        expires_at=utcnow() + timedelta(hours=get_settings().session_hours),
    ))
    db.commit()
    return token


def find_session(db: Session, token: str | None) -> UserSession | None:
    if not token:
        return None
    return db.scalar(select(UserSession).where(
        UserSession.token_hash == sha256(token), UserSession.expires_at > utcnow()))


def logout(db: Session, session: UserSession) -> None:
    db.delete(session)
    db.commit()
