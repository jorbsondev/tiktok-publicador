import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import ROOT, get_settings
from app.routes import (auth, calendar, dashboard, health, history, media, oauth, posts, queue, settings, videos,
                        webhooks)
from app.routes.common import CsrfError, LoginRequired, templates
from app.services.errors import DomainError, NotFoundError
from app.utils.logging import configure_logging

logger = logging.getLogger("app.http")

CSP = ("default-src 'self'; img-src 'self' blob: data: https:; media-src 'self' blob:; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def _error(request: Request, status: int, message: str) -> Response:
    if request.url.path.startswith(("/api/", "/webhooks/", "/health")) or "hx-request" in request.headers:
        return JSONResponse({"detail": message}, status)
    return templates.TemplateResponse(request, "error.html", {"status": status, "message": message}, status)


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level)
    app = FastAPI(title="TikTok Publisher", docs_url=None, redoc_url=None, openapi_url=None)
    # Sem CORSMiddleware: nenhuma outra origem pode ler as respostas.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[s.base_host, "localhost", "127.0.0.1", "testserver"]
                       if not s.is_production else [s.base_host, "127.0.0.1"])

    @app.middleware("http")
    async def headers_and_log(request: Request, call_next):
        started, request_id = time.perf_counter(), uuid.uuid4().hex[:12]
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Erro não tratado", extra={"request_id": request_id, "path": request.url.path})
            response = _error(request, 500, f"Erro interno. Código para consulta nos logs: {request_id}")
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if s.secure_cookies:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if not request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        path = request.url.path
        if not path.startswith(("/static/", "/health/")):
            # A query string fica de fora: o callback do OAuth recebe o código nela. A assinatura da mídia também.
            logger.info("request", extra={
                "request_id": request_id, "method": request.method,
                "path": "/media/[assinado]" if path.startswith("/media/") else path,
                "status": response.status_code, "ms": round((time.perf_counter() - started) * 1000)})
        return response

    @app.exception_handler(LoginRequired)
    async def login_required(request: Request, _):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Sua sessão terminou. Entre novamente."}, 401)
        if "hx-request" in request.headers:
            return Response(status_code=401, headers={"HX-Redirect": "/login"})
        return RedirectResponse("/login", 303)

    @app.exception_handler(CsrfError)
    async def csrf(request: Request, _):
        return _error(request, 403, "Pedido recusado por segurança. Recarregue a página e tente de novo.")

    @app.exception_handler(DomainError)
    async def domain(request: Request, exc: DomainError):
        return _error(request, 404 if isinstance(exc, NotFoundError) else 422, str(exc))

    @app.exception_handler(RequestValidationError)
    async def validation(request: Request, _):
        return _error(request, 422, "Dados inválidos.")

    @app.exception_handler(HTTPException)
    async def http(request: Request, exc: HTTPException):
        text = {404: "Página não encontrada.", 405: "Operação não permitida."}.get(exc.status_code, str(exc.detail))
        return _error(request, exc.status_code, text)

    app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")
    for module in (health, auth, media, webhooks, dashboard, videos, posts, queue, calendar, history, settings, oauth):
        app.include_router(module.router)
    return app


app = create_app()
