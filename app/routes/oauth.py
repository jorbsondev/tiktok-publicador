import logging
from datetime import timedelta

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

from app.config import get_settings
from app.integrations.tiktok.authentication import authorization_url
from app.integrations.tiktok.exceptions import TikTokError
from app.routes.common import CtxDep, TikTokDep
from app.services.errors import DomainError
from app.utils.datetime_utils import utcnow
from app.utils.security import new_token, same

router = APIRouter(prefix="/oauth/tiktok")
logger = logging.getLogger(__name__)


@router.get("/start")
def start(ctx: CtxDep):
    if not get_settings().oauth_configured:
        return ctx.redirect("/settings", "Configure as credenciais do TikTok no servidor.", error=True)
    ctx.session.oauth_state = new_token()
    ctx.session.oauth_state_expires_at = utcnow() + timedelta(minutes=10)
    ctx.db.commit()
    return RedirectResponse(authorization_url(ctx.session.oauth_state), 302)


@router.get("/callback")
def callback(ctx: CtxDep, tiktok: TikTokDep, code: str = "", state: str = "", error: str = ""):
    expected, expires = ctx.session.oauth_state, ctx.session.oauth_state_expires_at
    ctx.session.oauth_state = ctx.session.oauth_state_expires_at = None  # uso único
    ctx.db.commit()
    if not same(expected, state) or expires is None or expires < utcnow():
        return ctx.redirect("/settings", "Autorização inválida ou vencida. Tente conectar de novo.", error=True)
    if error or not code:
        return ctx.redirect("/settings", "O TikTok não concedeu a autorização.", error=True)
    try:
        tiktok.connect(code)
    except DomainError as exc:
        return ctx.redirect("/settings", str(exc), error=True)
    except TikTokError as exc:
        logger.warning("Falha no OAuth", extra={"error": str(exc)})
        return ctx.redirect("/settings", "Não foi possível concluir a conexão com o TikTok.", error=True)
    return ctx.redirect("/settings", "Conta conectada.")
