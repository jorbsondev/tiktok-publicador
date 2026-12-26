"""Execução das publicações pelo worker.

Garantias:
* cada etapa só grava se ainda tiver a concessão (lease_token) da publicação;
* a intenção é gravada antes da chamada de inicialização, e o publish_id logo depois;
* nada é repetido quando existe chance de o TikTok ter recebido a operação.
"""
import logging
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database.models import PostStatus as S
from app.database.models import PublishingMode, ScheduledPost
from app.integrations.tiktok import direct_post, draft_upload, status, transfer
from app.integrations.tiktok.exceptions import (TikTokAPIError, TikTokAuthError, TikTokError, TikTokTransportError,
                                                UploadURLExpired, describe)
from app.services import state_machine as sm
from app.services.settings_service import capability
from app.services.storage_service import Storage, StorageError
from app.services.tiktok_service import TikTokService, active_account
from app.utils.datetime_utils import utcnow
from app.utils.security import sign_media

logger = logging.getLogger(__name__)

LEASE = timedelta(minutes=15)
MAX_ATTEMPTS = 3
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
TRACK_LIMIT = timedelta(hours=24)
MEDIA_URL_TTL = 3 * 3600
# Recusas definitivas nesta tentativa, mas que o usuário pode repetir depois.
USER_RETRYABLE = {"reached_active_user_cap", "spam_risk_too_many_posts", "spam_risk_too_many_pending_share",
                  "url_ownership_unverified", "rate_limit_exceeded",
                  "unaudited_client_can_only_post_to_private_accounts"}


class LeaseLost(RuntimeError):
    """Outro processo assumiu a publicação, ou ela mudou."""


class NeedsUser(Exception):
    """A publicação depende de uma ação do usuário."""


class PublishingService:
    def __init__(self, sessions: sessionmaker[Session], storage: Storage, tiktok: TikTokService,
                 heartbeat: Callable[[], None] = lambda: None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.sessions, self.storage, self.tiktok = sessions, storage, tiktok
        self.heartbeat, self.sleep = heartbeat, sleep

    # ---------- reserva ----------

    @contextmanager
    def _owned(self, post_id: uuid.UUID, lease: uuid.UUID):
        with self.sessions.begin() as db:
            post = db.scalar(select(ScheduledPost).where(ScheduledPost.id == post_id).with_for_update())
            if post is None or post.lease_token != lease:
                raise LeaseLost(str(post_id))
            yield db, post

    def _renew(self, post_id: uuid.UUID, lease: uuid.UUID) -> None:
        with self._owned(post_id, lease) as (_, post):
            post.lease_until = utcnow() + LEASE
        self.heartbeat()

    @staticmethod
    def _grant(post: ScheduledPost) -> uuid.UUID:
        post.lease_token, post.lease_until = uuid.uuid4(), utcnow() + LEASE
        return post.lease_token

    @staticmethod
    def _release(post: ScheduledPost) -> None:
        post.lease_token = post.lease_until = None

    def claim_due(self) -> tuple[uuid.UUID, uuid.UUID] | None:
        """Reserva uma publicação vencida. SKIP LOCKED impede que dois workers peguem a mesma."""
        now = utcnow()
        with self.sessions.begin() as db:
            post = db.scalar(select(ScheduledPost).where(or_(
                and_(ScheduledPost.status == S.SCHEDULED, ScheduledPost.scheduled_at <= now),
                and_(ScheduledPost.status == S.RETRY_PENDING, ScheduledPost.next_attempt_at <= now),
                and_(ScheduledPost.status == S.READY, ScheduledPost.lease_until < now),
            )).order_by(ScheduledPost.scheduled_at).limit(1).with_for_update(skip_locked=True))
            if post is None:
                return None
            if post.status != S.READY:
                sm.transition(db, post, S.READY, "CLAIMED", "Reservado para execução.")
            else:
                sm.log(db, post, "RECLAIMED", "Execução retomada após interrupção.")
            return post.id, self._grant(post)

    def claim_poll(self) -> tuple[uuid.UUID, uuid.UUID] | None:
        now = utcnow()
        with self.sessions.begin() as db:
            post = db.scalar(select(ScheduledPost).where(
                ScheduledPost.status.in_([S.PROCESSING, S.PUBLISHING, S.UPLOADED_TO_INBOX]),
                ScheduledPost.publish_id.is_not(None), ScheduledPost.next_poll_at <= now,
                or_(ScheduledPost.lease_until.is_(None), ScheduledPost.lease_until < now),
            ).order_by(ScheduledPost.next_poll_at).limit(1).with_for_update(skip_locked=True))
            return None if post is None else (post.id, self._grant(post))

    # ---------- desfechos ----------

    def _fail(self, db: Session, post: ScheduledPost, message: str, retry_safe: bool, **details) -> None:
        sm.transition(db, post, S.FAILED, "FAILED", message, **details)
        post.last_error, post.retry_safe, post.outcome_unknown = message, retry_safe, False
        post.next_poll_at = None
        self._release(post)
        logger.error("Publicação falhou", extra={"post_id": str(post.id), "reason": message})

    def _manual(self, db: Session, post: ScheduledPost, message: str, unknown: bool = False, **details) -> None:
        sm.transition(db, post, S.MANUAL_ACTION_REQUIRED, "OUTCOME_UNKNOWN" if unknown else "MANUAL_ACTION_REQUIRED",
                      message, **details)
        post.last_error, post.outcome_unknown, post.next_poll_at = message, unknown, None
        self._release(post)
        logger.warning("Publicação aguarda o usuário", extra={"post_id": str(post.id), "reason": message})

    def _retry_or_fail(self, db: Session, post: ScheduledPost, message: str, **details) -> None:
        """Só para situações em que é certo que nada foi publicado."""
        if post.attempts >= MAX_ATTEMPTS:
            self._fail(db, post, f"{message} Tentativas esgotadas.", True, **details)
            return
        delay = RETRY_DELAYS[min(max(post.attempts - 1, 0), len(RETRY_DELAYS) - 1)]
        sm.transition(db, post, S.RETRY_PENDING, "RETRY_SCHEDULED", message,
                      publish_id_anterior=post.publish_id, **details)
        post.publish_id = post.init_requested_at = post.transfer_completed_at = post.next_poll_at = None
        post.last_error, post.next_attempt_at, post.outcome_unknown = message, utcnow() + delay, False
        self._release(post)

    # ---------- execução ----------

    def execute(self, post_id: uuid.UUID, lease: uuid.UUID) -> None:
        try:
            self._execute(post_id, lease)
        except LeaseLost:
            logger.warning("Concessão perdida; execução abandonada", extra={"post_id": str(post_id)})

    def _precheck(self, db: Session, post: ScheduledPost) -> None:
        if post.publishing_mode == PublishingMode.MANUAL:
            raise NeedsUser("Hora de publicar: baixe o vídeo, copie a legenda e publique pelo aplicativo do TikTok.")
        late = utcnow() - post.scheduled_at
        if post.attempts == 0 and late > timedelta(minutes=get_settings().scheduler_max_delay_minutes):
            raise NeedsUser("O horário passou enquanto o sistema estava parado. Confirme uma nova data.")
        account = active_account(db)
        cap = capability(post.publishing_mode, account)
        if not cap.available:
            raise NeedsUser(cap.reason)
        if post.consent_at is None or post.account_id != account.id:
            raise NeedsUser("É preciso confirmar novamente a autorização de envio para a conta conectada.")
        if post.video.validation_issues:
            raise NeedsUser("O TikTok recusaria este vídeo: " + " ".join(post.video.validation_issues))

    def _execute(self, post_id: uuid.UUID, lease: uuid.UUID) -> None:
        with self._owned(post_id, lease) as (db, post):
            try:
                self._precheck(db, post)
            except NeedsUser as exc:
                self._manual(db, post, str(exc))
                return
            video, direct = post.video, post.publishing_mode == PublishingMode.DIRECT_POST

        try:
            if self.storage.size(video.storage_path) != video.file_size:
                with self._owned(post_id, lease) as (db, post):
                    self._fail(db, post, "O arquivo do vídeo não está íntegro no armazenamento.", False)
                return
            creator = self.tiktok.creator_info() if direct else None
            # Renova o token antes de gravar a intenção: depois dela, só a inicialização.
            self.tiktok.access_token()
        except (TikTokError, StorageError) as exc:
            self._before_init_error(post_id, lease, exc)
            return

        method = get_settings().transfer_method
        with self._owned(post_id, lease) as (db, post):
            info = None
            if creator:
                try:
                    info = self._post_info(db, post, creator)
                except NeedsUser as exc:
                    self._manual(db, post, str(exc))
                    return
            sm.transition(db, post, S.PROCESSING, "INIT_REQUESTED", "Envio solicitado ao TikTok.",
                          metodo=method, tentativa=post.attempts + 1)
            post.attempts += 1
            post.init_requested_at, post.transfer_method = utcnow(), method
            post.publish_id = post.transfer_completed_at = post.next_poll_at = post.last_error = None

        source = (transfer.url_source(self._media_url(video)) if method == "PULL_FROM_URL"
                  else transfer.file_source(video.file_size))
        client = self.tiktok.client
        try:
            if direct:
                started = self.tiktok.call(lambda token: direct_post.init(client, token, info, source))
            else:
                started = self.tiktok.call(lambda token: draft_upload.init(client, token, source))
        except TikTokError as exc:
            self._init_error(post_id, lease, method, exc)
            return

        with self._owned(post_id, lease) as (db, post):
            post.publish_id = started.publish_id
            post.next_poll_at = utcnow()
            sm.log(db, post, "INIT_ACCEPTED", "O TikTok aceitou a operação; ainda não está concluída.",
                   publish_id=started.publish_id)

        if method == "FILE_UPLOAD":
            try:
                if not started.upload_url:
                    raise TikTokTransportError("O TikTok não devolveu o endereço de envio.", sent=True)
                transfer.upload_file(
                    client, started.upload_url, video.file_size, video.mime_type,
                    lambda start, length: self.storage.read(video.storage_path, start, length),
                    on_progress=lambda: self._renew(post_id, lease), sleep=self.sleep)
            except (TikTokError, UploadURLExpired, StorageError, OSError) as exc:
                # Existe publish_id: a consulta de status decide se é seguro repetir.
                with self._owned(post_id, lease) as (db, post):
                    sm.log(db, post, "TRANSFER_INTERRUPTED", str(exc))
                    post.last_error = str(exc)
                    self._release(post)
                return

        with self._owned(post_id, lease) as (db, post):
            if method == "FILE_UPLOAD":
                post.transfer_completed_at = utcnow()
                sm.log(db, post, "TRANSFER_COMPLETED", "Arquivo entregue ao TikTok.")
            if direct:
                sm.transition(db, post, S.PUBLISHING, "PUBLISHING", "Aguardando a confirmação do TikTok.")
            self._release(post)

    def _post_info(self, db: Session, post: ScheduledPost, creator) -> direct_post.PostInfo:
        """Confere as escolhas do usuário com os dados atuais do criador."""
        if post.privacy_level not in creator.privacy_level_options:
            raise NeedsUser("A privacidade escolhida não está mais disponível para a conta. Escolha novamente.")
        if post.privacy_level != "SELF_ONLY" and not get_settings().tiktok_app_audited:
            raise NeedsUser("Sem a auditoria do TikTok, só é possível publicar como “Somente eu”.")
        limit = creator.max_video_post_duration_sec
        if limit is not None and post.video.duration > limit:
            raise NeedsUser(f"A conta agora aceita vídeos de até {limit} segundos.")
        blocked = [n for n, chosen, off in (
            ("comentários", post.disable_comment, creator.comment_disabled),
            ("Duet", post.disable_duet, creator.duet_disabled),
            ("Stitch", post.disable_stitch, creator.stitch_disabled)) if off and not chosen]
        if blocked:
            sm.log(db, post, "INTERACTIONS_RESTRICTED",
                   f"Desativado nas configurações da conta: {', '.join(blocked)}.")
        return direct_post.PostInfo(
            title=post.caption, privacy_level=post.privacy_level,
            disable_comment=post.disable_comment or creator.comment_disabled,
            disable_duet=post.disable_duet or creator.duet_disabled,
            disable_stitch=post.disable_stitch or creator.stitch_disabled,
            brand_content_toggle=post.brand_content, brand_organic_toggle=post.brand_organic, is_aigc=post.is_aigc)

    @staticmethod
    def _media_url(video) -> str:
        expires = int(time.time()) + MEDIA_URL_TTL
        signature = sign_media(str(video.id), expires)
        return f"{get_settings().tiktok_verified_url_prefix}{video.id}/{expires}/{signature}/{video.stored_filename}"

    def _before_init_error(self, post_id, lease, exc: Exception) -> None:
        """Nada foi enviado ainda: repetir é seguro."""
        with self._owned(post_id, lease) as (db, post):
            if isinstance(exc, TikTokAuthError):
                self._manual(db, post, str(exc))
            elif isinstance(exc, TikTokAPIError) and not exc.server_side and exc.code != "rate_limit_exceeded":
                self._rejected(db, post, exc)
            else:
                post.attempts += 1
                message = describe(exc.code, exc.message) if isinstance(exc, TikTokAPIError) else str(exc)
                self._retry_or_fail(db, post, message)

    def _rejected(self, db: Session, post: ScheduledPost, exc: TikTokAPIError) -> None:
        message, details = describe(exc.code, exc.message), {"codigo": exc.code, "log_id": exc.log_id}
        if exc.code in {"scope_not_authorized", "privacy_level_option_mismatch"}:
            self._manual(db, post, message, **details)
        else:
            self._fail(db, post, message, exc.code in USER_RETRYABLE, **details)

    def _init_error(self, post_id, lease, method: str, exc: TikTokError) -> None:
        with self._owned(post_id, lease) as (db, post):
            if isinstance(exc, TikTokAuthError):
                self._manual(db, post, str(exc))
                return
            if isinstance(exc, TikTokAPIError) and not exc.server_side:
                if exc.code == "rate_limit_exceeded":
                    self._retry_or_fail(db, post, describe(exc.code))
                else:
                    self._rejected(db, post, exc)
                return
            not_sent = isinstance(exc, TikTokTransportError) and not exc.sent
            if not_sent or method == "FILE_UPLOAD":
                # Em FILE_UPLOAD nada pode ser publicado sem os bytes, que ainda não foram enviados.
                self._retry_or_fail(db, post, "O TikTok não respondeu ao pedido de envio.", erro=str(exc))
            else:
                self._manual(db, post, "O TikTok não respondeu e o resultado é desconhecido. Confira no aplicativo "
                                       "se o vídeo apareceu antes de tentar de novo.", unknown=True, erro=str(exc))

    # ---------- acompanhamento ----------

    def poll(self, post_id: uuid.UUID, lease: uuid.UUID) -> None:
        try:
            self._poll(post_id, lease)
        except LeaseLost:
            logger.warning("Concessão perdida na consulta de status", extra={"post_id": str(post_id)})

    def _poll(self, post_id: uuid.UUID, lease: uuid.UUID) -> None:
        with self._owned(post_id, lease) as (_, post):
            publish_id = post.publish_id
        try:
            result = self.tiktok.call(lambda token: status.fetch(self.tiktok.client, token, publish_id))
        except TikTokError as exc:
            with self._owned(post_id, lease) as (db, post):
                definitive = isinstance(exc, TikTokAuthError) or (
                    isinstance(exc, TikTokAPIError) and not exc.server_side and exc.code != "rate_limit_exceeded")
                message = describe(exc.code, exc.message) if isinstance(exc, TikTokAPIError) else str(exc)
                if post.status == S.UPLOADED_TO_INBOX:
                    sm.log(db, post, "STATUS_CHECK_FAILED", message)
                    post.next_poll_at = None
                    self._release(post)
                elif definitive:
                    self._manual(db, post, f"Não foi possível confirmar o resultado: {message}", unknown=True)
                else:
                    self._keep_polling(db, post)
            return
        with self._owned(post_id, lease) as (db, post):
            self._apply(db, post, result)

    def _keep_polling(self, db: Session, post: ScheduledPost) -> None:
        age = utcnow() - post.init_requested_at
        if age > TRACK_LIMIT:
            self._manual(db, post, "O TikTok não concluiu o processamento em 24 horas. Confira no aplicativo.",
                         unknown=True)
            return
        # De 15 s a 5 min, conforme a idade da operação. O limite da API é 30 consultas por minuto.
        post.next_poll_at = utcnow() + min(max(age / 4, timedelta(seconds=15)), timedelta(minutes=5))
        self._release(post)

    def _apply(self, db: Session, post: ScheduledPost, result: status.PublishStatus) -> None:
        direct = post.publishing_mode == PublishingMode.DIRECT_POST
        last = next((entry.details for entry in post.logs if entry.event == "TIKTOK_STATUS"), None)
        seen = {"status": result.status, "fail_reason": result.fail_reason}
        if last != seen:
            sm.log(db, post, "TIKTOK_STATUS", f"Estado no TikTok: {result.status or 'não informado'}.", **seen)

        if post.status == S.UPLOADED_TO_INBOX:
            if result.status == status.PUBLISH_COMPLETE and last != seen:
                sm.log(db, post, "DRAFT_POSTED_BY_USER", "O TikTok informa que o rascunho foi publicado no aplicativo.")
            post.next_poll_at = None
            self._release(post)
        elif result.status == status.PUBLISH_COMPLETE and direct:
            sm.transition(db, post, S.PUBLISHED, "PUBLISHED", "Publicação confirmada pelo TikTok.")
            post.published_at, post.tiktok_post_ids = utcnow(), result.post_ids or None
            self._finish(post)
        elif result.status in (status.SEND_TO_USER_INBOX, status.PUBLISH_COMPLETE) and not direct:
            sm.transition(db, post, S.UPLOADED_TO_INBOX, "UPLOADED_TO_INBOX",
                          "Rascunho entregue. Abra o TikTok para revisar e concluir a publicação.")
            self._finish(post)
        elif result.status == status.FAILED:
            message = describe(result.fail_reason or "sem motivo informado")
            if result.fail_reason in status.RETRYABLE_REASONS:
                self._retry_or_fail(db, post, message, fail_reason=result.fail_reason)
            else:
                self._fail(db, post, message, result.fail_reason in USER_RETRYABLE, fail_reason=result.fail_reason)
        elif (result.status == status.PROCESSING_UPLOAD and post.transfer_completed_at is None
              and result.uploaded_bytes is not None and result.uploaded_bytes < post.video.file_size):
            # O arquivo ficou incompleto e a upload_url não é guardada: esta operação não pode mais publicar nada.
            self._retry_or_fail(db, post, "O envio do arquivo foi interrompido.", bytes_enviados=result.uploaded_bytes)
        else:
            self._keep_polling(db, post)

    def _finish(self, post: ScheduledPost) -> None:
        post.last_error = post.next_poll_at = None
        post.outcome_unknown = False
        self._release(post)
