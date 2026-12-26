"""Conta conectada: tokens criptografados, renovação e chamadas autenticadas."""
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import TypeVar

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.database.models import ConnectionStatus as C
from app.database.models import PostStatus, ScheduledPost, TikTokAccount
from app.integrations.tiktok import authentication as auth
from app.integrations.tiktok import creator_info
from app.integrations.tiktok.client import TikTokClient
from app.integrations.tiktok.exceptions import TikTokAPIError, TikTokAuthError, TikTokError
from app.services.errors import DomainError
from app.utils.datetime_utils import utcnow
from app.utils.security import TokenDecryptError, decrypt, encrypt

logger = logging.getLogger(__name__)
T = TypeVar("T")
MARGIN = timedelta(minutes=5)


def active_account(db: Session) -> TikTokAccount | None:
    """A conta conectada; se não houver, a que precisa de nova autorização."""
    return db.scalar(select(TikTokAccount).where(TikTokAccount.connection_status != C.DISCONNECTED)
                     .order_by(TikTokAccount.connection_status, TikTokAccount.updated_at.desc()).limit(1))


def _store(account: TikTokAccount, tokens: auth.TokenSet) -> None:
    now = utcnow()
    account.access_token_encrypted = encrypt(tokens.access_token)
    account.refresh_token_encrypted = encrypt(tokens.refresh_token)
    account.access_token_expires_at = now + timedelta(seconds=tokens.expires_in)
    account.refresh_token_expires_at = now + timedelta(seconds=tokens.refresh_expires_in)
    account.scopes = ",".join(s.strip() for s in tokens.scope.split(",") if s.strip())
    account.connection_status = C.CONNECTED


def _wipe(account: TikTokAccount, status: C) -> None:
    account.access_token_encrypted = account.refresh_token_encrypted = None
    account.access_token_expires_at = account.refresh_token_expires_at = None
    account.connection_status = status


def _ensure_nothing_in_flight(db: Session) -> None:
    if db.scalar(select(func.count()).select_from(ScheduledPost).where(ScheduledPost.status.in_(
            [PostStatus.READY, PostStatus.PROCESSING, PostStatus.PUBLISHING]))):
        raise DomainError("Há um envio em andamento. Aguarde a conclusão para trocar ou desconectar a conta.")


class TikTokService:
    def __init__(self, sessions: sessionmaker[Session], client: TikTokClient) -> None:
        self.sessions, self.client = sessions, client

    def connect(self, code: str) -> TikTokAccount:
        tokens = auth.exchange_code(self.client, code)
        with self.sessions.begin() as db:
            current = active_account(db)
            if current and current.open_id != tokens.open_id:
                _ensure_nothing_in_flight(db)
                for other in db.scalars(select(TikTokAccount).where(TikTokAccount.open_id != tokens.open_id)):
                    _wipe(other, C.DISCONNECTED)
                db.flush()
            account = db.scalar(select(TikTokAccount).where(TikTokAccount.open_id == tokens.open_id).with_for_update())
            if account is None:
                account = TikTokAccount(open_id=tokens.open_id)
                db.add(account)
            _store(account, tokens)
        try:
            self.refresh_profile()
        except TikTokError as exc:
            logger.warning("Conta conectada, mas o perfil não foi lido", extra={"error": str(exc)})
        return account

    def refresh_profile(self) -> None:
        with self.sessions() as db:
            account = active_account(db)
            scopes = account.scope_list if account else []
        user = self.call(lambda token: auth.user_info(self.client, token, scopes))
        with self.sessions.begin() as db:
            account = active_account(db)
            if account and user:
                account.nickname = user.get("display_name") or account.nickname
                account.username = user.get("username") or account.username
                account.avatar_url = user.get("avatar_url") or account.avatar_url

    def disconnect(self) -> bool:
        """Apaga os tokens locais. Devolve se o TikTok confirmou a revogação."""
        with self.sessions.begin() as db:
            _ensure_nothing_in_flight(db)
            account = active_account(db)
            if account is None:
                return True
            try:
                token = decrypt(account.access_token_encrypted) if account.access_token_encrypted else None
            except TokenDecryptError:
                token = None
            _wipe(account, C.DISCONNECTED)
        if token is None:
            return False
        try:
            auth.revoke(self.client, token)
        except TikTokError:
            return False
        return True

    def authorization_removed(self, open_id: str) -> None:
        """Webhook authorization.removed: o token já foi revogado pelo TikTok."""
        with self.sessions.begin() as db:
            account = db.scalar(select(TikTokAccount).where(TikTokAccount.open_id == open_id).with_for_update())
            if account and account.connection_status == C.CONNECTED:
                _wipe(account, C.EXPIRED)

    def access_token(self, rejected: str | None = None) -> str:
        """Token válido. `rejected` é o token que o TikTok acabou de recusar, para forçar a renovação."""
        expired = False
        with self.sessions.begin() as db:
            # A trava evita que web e worker gastem o mesmo refresh token, que só vale uma vez.
            account = db.scalar(select(TikTokAccount).where(TikTokAccount.connection_status == C.CONNECTED)
                                .with_for_update())
            if account is None:
                raise TikTokAuthError("Nenhuma conta do TikTok conectada.")
            try:
                current = decrypt(account.access_token_encrypted)
                refresh_token = decrypt(account.refresh_token_encrypted)
            except TokenDecryptError as exc:
                raise TikTokAuthError(str(exc)) from exc
            if account.access_token_expires_at - MARGIN > utcnow() and current != rejected:
                return current
            if account.refresh_token_expires_at <= utcnow():
                expired = True
            else:
                try:
                    tokens = auth.refresh(self.client, refresh_token)
                    _store(account, tokens)
                    return tokens.access_token
                except TikTokAPIError as exc:
                    if exc.server_side or exc.http_status == 429:
                        raise
                    logger.warning("Renovação do token recusada", extra={"error_code": exc.code, "log_id": exc.log_id})
                    expired = True
            if expired:
                _wipe(account, C.EXPIRED)
        raise TikTokAuthError("A autorização do TikTok expirou. Conecte a conta novamente.")

    def call(self, operation: Callable[[str], T]) -> T:
        """Executa com token válido. Um 401 significa que nada foi processado, então repetir é seguro."""
        token = self.access_token()
        try:
            return operation(token)
        except TikTokAPIError as exc:
            if exc.code != "access_token_invalid":
                raise
        token = self.access_token(rejected=token)
        try:
            return operation(token)
        except TikTokAPIError as exc:
            if exc.code == "access_token_invalid":
                raise TikTokAuthError("O TikTok recusou a autorização. Conecte a conta novamente.") from exc
            raise

    def creator_info(self) -> creator_info.CreatorInfo:
        return self.call(lambda token: creator_info.query(self.client, token))
