from fastapi import APIRouter

from app.config import get_settings
from app.database.models import PublishingMode
from app.integrations.tiktok.exceptions import TikTokError
from app.routes.common import CtxDep, FormDep, TikTokDep
from app.services import settings_service
from app.services.errors import DomainError
from app.services.tiktok_service import active_account

router = APIRouter(prefix="/settings")


@router.get("")
def settings_page(ctx: CtxDep):
    account = active_account(ctx.db)
    return ctx.render("settings.html", account=account, s=get_settings(),
                      caps={m: settings_service.capability(m, account) for m in PublishingMode},
                      upload_limit=settings_service.get_upload_limit_mb(ctx.db))


@router.post("/preferences")
def preferences(ctx: CtxDep, form: FormDep):
    def save():
        try:
            limit = int(str(form.get("upload_max_mb", "")))
        except ValueError as exc:
            raise DomainError("Informe o limite de upload em MB.") from exc
        settings_service.save_preferences(ctx.db, str(form.get("timezone", "")), limit)
    return ctx.action(save, "Preferências salvas.", "/settings")


@router.post("/tiktok/verify")
def verify(ctx: CtxDep, form: FormDep, tiktok: TikTokDep):
    try:
        tiktok.refresh_profile()
    except TikTokError as exc:
        return ctx.redirect("/settings", f"Falha na verificação: {exc}", error=True)
    return ctx.redirect("/settings", "Conexão confirmada pelo TikTok.")


@router.post("/tiktok/disconnect")
def disconnect(ctx: CtxDep, form: FormDep, tiktok: TikTokDep):
    try:
        revoked = tiktok.disconnect()
    except DomainError as exc:
        return ctx.redirect("/settings", str(exc), error=True)
    if revoked:
        return ctx.redirect("/settings", "Conta desconectada.")
    return ctx.redirect("/settings", "Tokens apagados daqui, mas o TikTok não confirmou a revogação. Remova o acesso "
                                     "também nas configurações do aplicativo do TikTok.", error=True)
