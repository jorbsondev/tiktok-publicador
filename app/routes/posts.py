import logging
import uuid
from datetime import date, datetime, time

from fastapi import APIRouter
from pydantic import ValidationError

from app.config import get_settings
from app.database.models import PublishingMode
from app.integrations.tiktok.creator_info import CreatorInfo
from app.integrations.tiktok.exceptions import TikTokAPIError, TikTokError, describe
from app.routes.common import Ctx, CtxDep, FormDep, TikTokDep, back_path
from app.schemas.scheduled_post import CAPTION_MAX_UTF16, PostInput
from app.services import scheduling_service as scheduling
from app.services import upload_service
from app.services.errors import DomainError
from app.services.settings_service import capability
from app.services.tiktok_service import TikTokService, active_account
from app.utils.datetime_utils import to_local

router = APIRouter(prefix="/posts")
logger = logging.getLogger(__name__)


def _creator(tiktok: TikTokService) -> tuple[CreatorInfo | None, str]:
    try:
        creator = tiktok.creator_info()
    except TikTokAPIError as exc:
        return None, describe(exc.code, exc.message)
    except TikTokError as exc:
        return None, str(exc)
    if not creator.privacy_level_options:
        return None, "O TikTok não informou as opções de privacidade desta conta. Tente mais tarde."
    return creator, ""


def _panel(ctx: Ctx, tiktok: TikTokService, mode: str, creator: CreatorInfo | None = None) -> dict:
    cap = capability(mode, active_account(ctx.db))
    error = ""
    if cap.available and mode == PublishingMode.DIRECT_POST and creator is None:
        creator, error = _creator(tiktok)
    return {"mode": mode, "cap": cap, "creator": creator, "creator_error": error,
            "privacy_blocked": scheduling.privacy_blocked, "pull": get_settings().transfer_method == "PULL_FROM_URL"}


def _form(ctx: Ctx, tiktok: TikTokService, values: dict, post=None, error: str = "", status: int = 200,
          creator: CreatorInfo | None = None):
    account = active_account(ctx.db)
    mode = values.get("publishing_mode") or PublishingMode.MANUAL
    return ctx.render(
        "post_form.html", status, v=values, post=post, error=error, videos=upload_service.list_videos(ctx.db),
        caps={m: capability(m, account) for m in PublishingMode}, caption_max=CAPTION_MAX_UTF16,
        **_panel(ctx, tiktok, mode, creator))


@router.get("/new")
def new_post(ctx: CtxDep, tiktok: TikTokDep, video_id: str = "", day: str = ""):
    return _form(ctx, tiktok, {"video_id": video_id, "day": day})


@router.get("/options")
def options(ctx: CtxDep, tiktok: TikTokDep, publishing_mode: PublishingMode):
    """Painel do modo escolhido. Sempre em branco: nada pode vir pré-selecionado."""
    return ctx.render("components/mode_panel.html", v={}, **_panel(ctx, tiktok, publishing_mode))


@router.get("/{post_id}")
def detail(post_id: uuid.UUID, ctx: CtxDep):
    template = "components/post_status.html" if ctx.is_htmx else "post_detail.html"
    return ctx.render(template, post=scheduling.get_post(ctx.db, post_id))


@router.get("/{post_id}/edit")
def edit(post_id: uuid.UUID, ctx: CtxDep, tiktok: TikTokDep):
    post = scheduling.get_post(ctx.db, post_id)
    when = to_local(post.scheduled_at, ctx.tz) if post.scheduled_at else None
    return _form(ctx, tiktok, {
        "video_id": str(post.video_id), "title": post.title, "caption": post.caption,
        "day": when.strftime("%Y-%m-%d") if when else "", "hour": when.strftime("%H:%M") if when else "",
        "publishing_mode": post.publishing_mode}, post)


def _save(ctx: Ctx, tiktok: TikTokService, form, post_id: uuid.UUID | None):
    values = {k: str(v) for k, v in form.items() if k in PostInput.model_fields}
    schedule = form.get("action") == "schedule"
    creator = None
    try:
        try:
            data = PostInput.model_validate(values)
        except ValidationError as exc:
            first = exc.errors()[0]
            field = first["loc"][0] if first["loc"] else ""
            raise DomainError(str(first["ctx"]["error"]) if "error" in first.get("ctx", {}) else {
                "video_id": "Escolha um vídeo.", "day": "Data inválida.", "hour": "Horário inválido.",
            }.get(field, "Confira os dados informados.")) from exc
        if schedule and data.publishing_mode == PublishingMode.DIRECT_POST and capability(
                data.publishing_mode, active_account(ctx.db)).available:
            creator, problem = _creator(tiktok)
            if creator is None:
                raise DomainError(problem)
        post = scheduling.save_post(ctx.db, data, schedule, creator, post_id)
    except DomainError as exc:
        ctx.db.rollback()
        existing = scheduling.get_post(ctx.db, post_id) if post_id else None
        return _form(ctx, tiktok, values, existing, str(exc), 422, creator)
    return ctx.redirect(f"/posts/{post.id}", "Publicação agendada." if schedule else "Rascunho salvo.")


@router.post("")
def create(ctx: CtxDep, tiktok: TikTokDep, form: FormDep):
    return _save(ctx, tiktok, form, None)


@router.post("/{post_id}")
def update(post_id: uuid.UUID, ctx: CtxDep, tiktok: TikTokDep, form: FormDep):
    return _save(ctx, tiktok, form, post_id)


SIMPLE_ACTIONS = {
    "cancel": (scheduling.cancel, "Agendamento cancelado."),
    "retry": (scheduling.retry, "Nova tentativa na próxima passagem do agendador."),
    "check": (scheduling.request_status_check, "O agendador vai consultar o TikTok em instantes."),
    "manual-done": (scheduling.mark_manual_done, "Marcado como publicado manualmente."),
    "confirm-not-published": (scheduling.confirm_not_published, "Voltou para rascunho e pode ser editado."),
}


@router.post("/{post_id}/repeat")
def repeat(post_id: uuid.UUID, ctx: CtxDep, form: FormDep):
    try:
        day = date.fromisoformat(str(form.get("day", "")))
        hour: time = datetime.strptime(str(form.get("hour", ""))[:5], "%H:%M").time()
        copy = scheduling.repeat(ctx.db, post_id, day, hour)
    except ValueError:
        return ctx.redirect(f"/posts/{post_id}", "Informe a data e o horário.", error=True)
    except DomainError as exc:
        ctx.db.rollback()
        return ctx.redirect(f"/posts/{post_id}", str(exc), error=True)
    if copy.publishing_mode == PublishingMode.MANUAL:
        return ctx.redirect(f"/posts/{copy.id}", "Cópia agendada.")
    return ctx.redirect(f"/posts/{copy.id}/edit", "Cópia criada. Confirme as opções de envio para agendar.")


@router.post("/{post_id}/move")
def move(post_id: uuid.UUID, ctx: CtxDep, form: FormDep):
    direction = "up" if form.get("direction") == "up" else "down"
    return ctx.action(lambda: scheduling.swap_with_neighbor(ctx.db, post_id, direction), "Horários trocados.", "/queue")


@router.post("/{post_id}/{action}")
def act(post_id: uuid.UUID, action: str, ctx: CtxDep, form: FormDep):
    if action not in SIMPLE_ACTIONS:
        raise DomainError("Operação desconhecida.")
    operation, message = SIMPLE_ACTIONS[action]
    return ctx.action(lambda: operation(ctx.db, post_id), message, back_path(form, f"/posts/{post_id}"))
