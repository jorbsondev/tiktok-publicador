"""Cadastro, edição e agendamento. Travas de linha impedem corrida com o worker."""
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database.models import PostStatus as S
from app.database.models import PublishingMode, ScheduledPost, Video
from app.integrations.tiktok.creator_info import CreatorInfo
from app.schemas.scheduled_post import PostInput
from app.services import state_machine as sm
from app.services.errors import DomainError, NotFoundError
from app.services.settings_service import capability, get_timezone
from app.services.tiktok_service import active_account
from app.utils.datetime_utils import day_bounds, local_to_utc, utcnow

_TRACKED = ("video_id", "title", "caption", "scheduled_at", "publishing_mode", "privacy_level", "disable_comment",
            "disable_duet", "disable_stitch", "is_aigc", "commercial_content_disclosure", "brand_organic",
            "brand_content")


def get_post(db: Session, post_id: uuid.UUID, lock: bool = False) -> ScheduledPost:
    stmt = select(ScheduledPost).where(ScheduledPost.id == post_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    else:
        stmt = stmt.options(joinedload(ScheduledPost.video))
    post = db.scalar(stmt)
    if post is None:
        raise NotFoundError("Publicação não encontrada.")
    return post


def privacy_blocked(option: str) -> str | None:
    """Motivo pelo qual uma opção devolvida pelo TikTok ainda não pode ser usada."""
    if option != "SELF_ONLY" and not get_settings().tiktok_app_audited:
        return "disponível após a auditoria do aplicativo"
    return None


def validate_direct_post(data: PostInput, video: Video, creator: CreatorInfo) -> None:
    """Regras de tela obrigatórias das Content Sharing Guidelines, repetidas no servidor."""
    if not data.privacy_level:
        raise DomainError("Escolha quem pode ver o vídeo.")
    if data.privacy_level not in creator.privacy_level_options:
        raise DomainError("A privacidade escolhida não está disponível para esta conta.")
    if reason := privacy_blocked(data.privacy_level):
        raise DomainError(f"Privacidade indisponível: {reason}.")
    for allowed, disabled, name in (
        (data.allow_comment, creator.comment_disabled, "Comentários"),
        (data.allow_duet, creator.duet_disabled, "Duet"),
        (data.allow_stitch, creator.stitch_disabled, "Stitch"),
    ):
        if allowed and disabled:
            raise DomainError(f"{name}: desativado nas configurações da conta do TikTok.")
    if data.commercial_content_disclosure and not (data.brand_organic or data.brand_content):
        raise DomainError("Indique se o conteúdo promove você, um terceiro ou ambos.")
    if data.brand_content and data.privacy_level == "SELF_ONLY":
        raise DomainError("Conteúdo de marca não pode ter visibilidade privada.")
    limit = creator.max_video_post_duration_sec
    if limit is not None and video.duration > limit:
        raise DomainError(f"O vídeo tem {video.duration:.0f} s e esta conta aceita até {limit} s.")


def _snapshot(post: ScheduledPost) -> dict:
    return {k: (v if isinstance(v := getattr(post, k), (bool, type(None))) else str(v)) for k in _TRACKED}


def _reset_operation(post: ScheduledPost) -> None:
    for field in ("publish_id", "tiktok_post_ids", "transfer_method", "last_error", "next_attempt_at", "next_poll_at",
                  "init_requested_at", "transfer_completed_at", "lease_token", "lease_until", "manual_done_at"):
        setattr(post, field, None)
    post.attempts, post.retry_safe = 0, False


def _schedule_time(db: Session, data: PostInput) -> datetime | None:
    if data.day is None or data.hour is None:
        return None
    try:
        return local_to_utc(data.day, data.hour, get_timezone(db))
    except ValueError as exc:
        raise DomainError(str(exc)) from exc


def save_post(db: Session, data: PostInput, schedule: bool, creator: CreatorInfo | None = None,
              post_id: uuid.UUID | None = None) -> ScheduledPost:
    """Cria ou edita. `creator` são dados recém-consultados, obrigatórios para agendar Direct Post."""
    video = db.get(Video, data.video_id)
    if video is None:
        raise DomainError("Escolha um vídeo.")
    when = _schedule_time(db, data)
    account = active_account(db)
    if schedule:
        if when is None:
            raise DomainError("Informe a data e o horário.")
        if when <= utcnow():
            raise DomainError("O horário precisa estar no futuro.")
        if data.publishing_mode != PublishingMode.MANUAL:
            cap = capability(data.publishing_mode, account)
            if not cap.available:
                raise DomainError(cap.reason)
            if video.validation_issues:
                raise DomainError("O TikTok recusaria este vídeo: " + " ".join(video.validation_issues))
            if data.publishing_mode == PublishingMode.DIRECT_POST:
                if creator is None:
                    raise DomainError("Não foi possível consultar a conta no TikTok. Tente novamente.")
                validate_direct_post(data, video, creator)
            if not data.consent:
                raise DomainError("Confirme a autorização de envio ao TikTok.")

    if post_id is None:
        post = ScheduledPost(id=uuid.uuid4(), status=S.DRAFT)
        before = None
    else:
        post = get_post(db, post_id, lock=True)
        if post.status not in sm.EDITABLE:
            raise DomainError(f"Uma publicação em “{sm.LABELS[S(post.status)]}” não pode ser editada.")
        if post.outcome_unknown:
            raise DomainError("Verifique primeiro no TikTok se esta publicação foi concluída.")
        before = _snapshot(post)

    direct = data.publishing_mode == PublishingMode.DIRECT_POST
    post.video_id, post.title, post.caption = data.video_id, data.title, data.caption
    post.scheduled_at, post.publishing_mode = when, data.publishing_mode
    post.privacy_level = data.privacy_level if direct else None
    post.disable_comment = not data.allow_comment if direct else None
    post.disable_duet = not data.allow_duet if direct else None
    post.disable_stitch = not data.allow_stitch if direct else None
    post.is_aigc = data.is_aigc if direct else False
    post.commercial_content_disclosure = data.commercial_content_disclosure if direct else False
    post.brand_organic = data.brand_organic if direct else False
    post.brand_content = data.brand_content if direct else False
    consented = schedule and data.publishing_mode != PublishingMode.MANUAL
    post.consent_at = utcnow() if consented else None
    post.account_id = account.id if consented else None

    if before is None:
        db.add(post)
        db.flush()
        sm.log(db, post, "CREATED", "Conteúdo cadastrado.")
    else:
        old_publish_id = post.publish_id
        _reset_operation(post)
        after = _snapshot(post)
        changes = {k: {"antes": before[k], "depois": after[k]} for k in _TRACKED if before[k] != after[k]}
        if old_publish_id:
            changes["publish_id"] = {"antes": old_publish_id, "depois": None}
        if changes:
            sm.log(db, post, "EDITED", "Conteúdo alterado.", alteracoes=changes)
    target = S.SCHEDULED if schedule else S.DRAFT
    if post.status != target:
        sm.transition(db, post, target, "SCHEDULED" if schedule else "SAVED_AS_DRAFT",
                      "Publicação agendada." if schedule else "Salvo como rascunho.")
    db.commit()
    return post


def cancel(db: Session, post_id: uuid.UUID) -> ScheduledPost:
    post = get_post(db, post_id, lock=True)
    if post.outcome_unknown:
        raise DomainError("Verifique primeiro no TikTok se esta publicação foi concluída.")
    if post.manual_done_at:
        raise DomainError("Esta publicação já foi concluída manualmente.")
    sm.transition(db, post, S.CANCELLED, "CANCELLED", "Agendamento cancelado.")
    db.commit()
    return post


def retry(db: Session, post_id: uuid.UUID) -> ScheduledPost:
    post = get_post(db, post_id, lock=True)
    if post.status != S.FAILED or not post.retry_safe or post.outcome_unknown:
        raise DomainError("Esta operação não pode ser repetida com segurança.")
    old = post.publish_id
    sm.transition(db, post, S.RETRY_PENDING, "RETRY_REQUESTED", "Nova tentativa solicitada.", publish_id_anterior=old)
    _reset_operation(post)
    post.next_attempt_at = utcnow()
    db.commit()
    return post


def repeat(db: Session, post_id: uuid.UUID, data_day, data_hour) -> ScheduledPost:
    """Copia para uma nova data. Modos com envio ao TikTok viram rascunho, pois exigem novo consentimento."""
    source = get_post(db, post_id)
    data = PostInput(
        video_id=source.video_id, title=source.title, caption=source.caption, day=data_day, hour=data_hour,
        publishing_mode=source.publishing_mode, is_aigc=source.is_aigc)
    when = _schedule_time(db, data)
    if when is None or when <= utcnow():
        raise DomainError("Informe uma data e um horário no futuro.")
    copy = save_post(db, data, schedule=source.publishing_mode == PublishingMode.MANUAL)
    sm.log(db, copy, "REPEATED_FROM", "Cópia de outra publicação.", origem=str(source.id))
    db.commit()
    return copy


def swap_with_neighbor(db: Session, post_id: uuid.UUID, direction: str) -> None:
    """Reorganiza a fila trocando o horário com a publicação agendada vizinha."""
    now = utcnow()
    queue = list(db.scalars(
        select(ScheduledPost).where(ScheduledPost.status == S.SCHEDULED, ScheduledPost.scheduled_at > now)
        .order_by(ScheduledPost.scheduled_at, ScheduledPost.id).with_for_update()
        .execution_options(populate_existing=True)))
    index = next((i for i, p in enumerate(queue) if p.id == post_id), None)
    if index is None:
        raise DomainError("Só é possível reorganizar publicações agendadas.")
    other = index + (-1 if direction == "up" else 1)
    if not 0 <= other < len(queue):
        raise DomainError("Não há outra publicação agendada nessa direção.")
    a, b = queue[index], queue[other]
    a.scheduled_at, b.scheduled_at = b.scheduled_at, a.scheduled_at
    for post, was in ((a, b.scheduled_at), (b, a.scheduled_at)):
        sm.log(db, post, "RESCHEDULED", "Horário trocado na fila.",
               antes=was.isoformat(), depois=post.scheduled_at.isoformat())
    db.commit()


def mark_manual_done(db: Session, post_id: uuid.UUID) -> ScheduledPost:
    post = get_post(db, post_id, lock=True)
    if post.status != S.MANUAL_ACTION_REQUIRED or post.publishing_mode != PublishingMode.MANUAL or post.manual_done_at:
        raise DomainError("Esta publicação não está aguardando conclusão manual.")
    post.manual_done_at = utcnow()
    sm.log(db, post, "MANUAL_DONE", "Usuário informou que publicou no aplicativo do TikTok.")
    db.commit()
    return post


def confirm_not_published(db: Session, post_id: uuid.UUID) -> ScheduledPost:
    """O usuário conferiu no TikTok que nada foi publicado: libera a edição."""
    post = get_post(db, post_id, lock=True)
    if not post.outcome_unknown:
        raise DomainError("Esta publicação não tem resultado pendente de verificação.")
    old = post.publish_id
    sm.transition(db, post, S.DRAFT, "CONFIRMED_NOT_PUBLISHED",
                  "Usuário conferiu no TikTok que não houve publicação.", publish_id_anterior=old)
    post.outcome_unknown = False
    _reset_operation(post)
    post.consent_at = None
    db.commit()
    return post


def request_status_check(db: Session, post_id: uuid.UUID) -> ScheduledPost:
    """Pede ao worker uma nova consulta do publish_id; nunca repete a publicação."""
    post = get_post(db, post_id, lock=True)
    if not post.publish_id or post.status not in {
            S.PROCESSING, S.PUBLISHING, S.UPLOADED_TO_INBOX, S.MANUAL_ACTION_REQUIRED}:
        raise DomainError("Não há operação no TikTok para consultar.")
    if post.status == S.MANUAL_ACTION_REQUIRED:
        sm.transition(db, post, S.PROCESSING, "STATUS_CHECK_REQUESTED", "Nova consulta de status solicitada.")
        post.init_requested_at = utcnow()  # reinicia o prazo de acompanhamento
    else:
        sm.log(db, post, "STATUS_CHECK_REQUESTED", "Nova consulta de status solicitada.")
    post.next_poll_at = utcnow()
    db.commit()
    return post


def queue_posts(db: Session) -> list[ScheduledPost]:
    return list(db.scalars(
        select(ScheduledPost).options(joinedload(ScheduledPost.video))
        .where(ScheduledPost.status.in_(sm.QUEUE), ScheduledPost.manual_done_at.is_(None))
        .order_by(ScheduledPost.scheduled_at.asc().nulls_last(), ScheduledPost.id)))


def posts_between(db: Session, start, end, tz: str) -> list[ScheduledPost]:
    return list(db.scalars(
        select(ScheduledPost).options(joinedload(ScheduledPost.video))
        .where(ScheduledPost.scheduled_at >= day_bounds(start, tz)[0], ScheduledPost.scheduled_at < day_bounds(end, tz)[1],
               ScheduledPost.status != S.CANCELLED)
        .order_by(ScheduledPost.scheduled_at)))
