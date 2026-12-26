from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.connection import get_db
from app.routes.common import COOKIE, CsrfError, CtxDep, FormDep, check_origin, set_session_cookie, templates
from app.services import auth_service
from app.utils.security import limiter, new_token, same

router = APIRouter()
LOGIN_COOKIE = "tp_login"


def _page(request: Request, error: str = "", status: int = 200):
    token = new_token()
    response = templates.TemplateResponse(request, "login.html", {"csrf": token, "error": error}, status)
    response.set_cookie(LOGIN_COOKIE, token, max_age=3600, httponly=True, samesite="strict",
                        secure=get_settings().secure_cookies)
    return response


@router.get("/login")
def login_page(request: Request):
    return _page(request)


async def _login_form(request: Request):
    check_origin(request)
    form = await request.form(max_files=0, max_fields=5)
    if not same(str(form.get("csrf_token", "")), request.cookies.get(LOGIN_COOKIE)):
        raise CsrfError
    return form


@router.post("/login")
def login(request: Request, form=Depends(_login_form), db: Annotated[Session, Depends(get_db)] = None):
    username, password = str(form.get("username", "")), str(form.get("password", ""))[:1024]
    ip = request.client.host if request.client else "?"
    if not (limiter.allow(f"login:{ip}", 10, 900) and limiter.allow(f"login-user:{username.lower()[:64]}", 20, 900)):
        return _page(request, "Muitas tentativas. Aguarde 15 minutos.", 429)
    token = auth_service.login(db, username, password)
    if token is None:
        return _page(request, "Usuário ou senha incorretos.", 401)
    response = RedirectResponse("/", 303)
    set_session_cookie(response, token)
    response.delete_cookie(LOGIN_COOKIE)
    return response


@router.post("/logout")
def logout(ctx: CtxDep, form: FormDep):
    auth_service.logout(ctx.db, ctx.session)
    response = RedirectResponse("/login", 303)
    response.delete_cookie(COOKIE)
    return response
