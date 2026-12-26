"""Sessão, CSRF, renderização e respostas de arquivo comuns às rotas."""
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Annotated
from urllib.parse import quote, urlparse

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from app.config import ROOT, get_settings
from app.database.connection import get_db, get_session_factory
from app.database.models import PublishingMode, UserSession
from app.integrations.tiktok.client import TikTokClient
from app.services import history_service
from app.services import state_machine as sm
from app.services.auth_service import find_session
from app.services.errors import DomainError
from app.services.settings_service import get_timezone
from app.services.storage_service import Storage
from app.services.tiktok_service import TikTokService
from app.utils.datetime_utils import to_local, utcnow
from app.utils.security import same

COOKIE = "tp_session"
MODE_LABELS = {PublishingMode.DIRECT_POST: "Direct Post", PublishingMode.DRAFT_UPLOAD: "Rascunho no TikTok",
               PublishingMode.MANUAL: "Manual"}
PRIVACY_LABELS = {"PUBLIC_TO_EVERYONE": "Todos", "MUTUAL_FOLLOW_FRIENDS": "Amigos",
                  "FOLLOWER_OF_CREATOR": "Seguidores", "SELF_ONLY": "Somente eu"}


class LoginRequired(Exception):
    pass


class CsrfError(Exception):
    pass


def _filesize(n: int) -> str:
    return f"{n / 1024**3:.2f} GB".replace(".", ",") if n >= 1024**3 else f"{n / 1024**2:.1f} MB".replace(".", ",")


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


templates = Jinja2Templates(directory=ROOT / "app" / "templates")
templates.env.filters.update(filesize=_filesize, clock=_clock)
templates.env.globals.update(STATUS=sm.LABELS, MODES=MODE_LABELS, PRIVACY=PRIVACY_LABELS, EDITABLE=sm.EDITABLE,
                             IN_FLIGHT=sm.IN_FLIGHT)


class Ctx:
    """Contexto de uma requisição autenticada."""

    def __init__(self, request: Request, db: Session, session: UserSession) -> None:
        self.request, self.db, self.session = request, db, session
        self.tz = get_timezone(db)

    @property
    def is_htmx(self) -> bool:
        return "hx-request" in self.request.headers

    def local(self, value: datetime | None, fmt: str = "%d/%m/%Y %H:%M") -> str:
        return to_local(value, self.tz).strftime(fmt) if value else "—"

    def render(self, template: str, status: int = 200, **context) -> Response:
        flash = None
        if not self.is_htmx and self.session.flash:
            flash, self.session.flash = self.session.flash, None
            self.db.commit()
        kind, _, text = (flash or "").partition(":")
        return templates.TemplateResponse(self.request, template, {
            "csrf": self.session.csrf_token, "username": self.session.user.username, "tz": self.tz,
            "local": self.local, "now": utcnow(), "alert_count": history_service.alert_count(self.db),
            "flash": {"kind": kind, "text": text} if text else None, **context}, status)

    def redirect(self, path: str, message: str = "", error: bool = False) -> RedirectResponse:
        if message:
            self.session.flash = f"{'error' if error else 'ok'}:{message}"
            self.db.commit()
        return RedirectResponse(path, 303)

    def action(self, operation: Callable[[], object], ok: str, back: str) -> RedirectResponse:
        """Executa uma ação de botão e volta com o resultado."""
        try:
            operation()
        except DomainError as exc:
            self.db.rollback()
            return self.redirect(back, str(exc), error=True)
        return self.redirect(back, ok)


def get_ctx(request: Request, db: Annotated[Session, Depends(get_db)]) -> Ctx:
    session = find_session(db, request.cookies.get(COOKIE))
    if session is None:
        raise LoginRequired
    return Ctx(request, db, session)


def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise CsrfError


async def csrf_form(request: Request, ctx: Annotated[Ctx, Depends(get_ctx)]) -> FormData:
    """Exige o token CSRF da sessão em todo POST de formulário."""
    check_origin(request)
    form = await request.form(max_files=0, max_fields=60)
    if not same(str(form.get("csrf_token", "")), ctx.session.csrf_token):
        raise CsrfError
    return form


def csrf_header(request: Request, ctx: Annotated[Ctx, Depends(get_ctx)]) -> Ctx:
    check_origin(request)
    if not same(request.headers.get("x-csrf-token"), ctx.session.csrf_token):
        raise CsrfError
    return ctx


@lru_cache
def get_tiktok() -> TikTokService:
    return TikTokService(get_session_factory(), TikTokClient())


CtxDep = Annotated[Ctx, Depends(get_ctx)]
FormDep = Annotated[FormData, Depends(csrf_form)]
TikTokDep = Annotated[TikTokService, Depends(get_tiktok)]


def back_path(form: FormData, default: str) -> str:
    """Destino após a ação; só caminhos internos."""
    path = str(form.get("back", ""))
    return path if re.fullmatch(r"/(?![/\\])[\w\-/?=&.]*", path) else default


def set_session_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(COOKIE, token, max_age=int(timedelta(hours=s.session_hours).total_seconds()),
                        httponly=True, secure=s.secure_cookies, samesite="lax")


def serve_object(request: Request, storage: Storage, key: str, mime: str, download_name: str | None = None,
                 cache: str = "private, max-age=3600") -> Response:
    """Entrega um objeto em blocos, com suporte a Range (necessário para o player e para o TikTok)."""
    size = storage.size(key)
    if size is None:
        return Response(status_code=404)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": cache}
    if download_name:
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(download_name)}"
    start, end, status = 0, size - 1, 200
    if match := re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("range", "")):
        first, last = match.groups()
        if first or last:
            start = int(first) if first else max(size - int(last), 0)
            end = min(int(last), size - 1) if first and last else size - 1
            if start > end:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers, media_type=mime)
    return StreamingResponse(storage.read(key, start, end - start + 1), status, headers, mime)
