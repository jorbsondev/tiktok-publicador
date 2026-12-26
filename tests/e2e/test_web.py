"""Aplicação completa pelo HTTP: login, upload, agendamento, worker e telas."""
import hashlib
import hmac
import json
import re
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.database.models import ScheduledPost, TikTokAccount, UserSession, Video
from app.main import app
from app.routes import webhooks
from app.routes.common import get_tiktok
from app.scheduler.tasks import run_cycle
from app.services.auth_service import set_password
from app.utils.datetime_utils import to_local, utcnow
from app.utils.security import sign_media

PASSWORD = "senha-de-teste-123"


@pytest.fixture
def anon(tiktok, monkeypatch):
    app.dependency_overrides[get_tiktok] = lambda: tiktok
    monkeypatch.setattr(webhooks, "get_tiktok", lambda: tiktok)
    with TestClient(app, follow_redirects=False) as client:
        yield client
    app.dependency_overrides.clear()


def login(client, password=PASSWORD):
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/login").text)[1]
    return client.post("/login", data={"csrf_token": token, "username": "ana", "password": password})


@pytest.fixture
def web(anon, db):
    set_password(db, "ana", PASSWORD)
    assert login(anon).headers["location"] == "/"
    anon.csrf = db.query(UserSession).one().csrf_token

    def submit(path, **data):
        return anon.post(path, data={"csrf_token": anon.csrf, **data})
    anon.submit = submit
    return anon


def when(delta=timedelta(days=1)):
    local = to_local(utcnow() + delta, "America/Bahia")
    return {"day": local.strftime("%Y-%m-%d"), "hour": local.strftime("%H:%M")}


PAGES = ["/", "/videos", "/videos/upload", "/queue", "/calendar", "/calendar?view=week", "/calendar?view=day",
         "/history", "/settings", "/posts/new"]


def test_paginas_exigem_login(anon):
    for path in PAGES:
        assert anon.get(path).headers["location"] == "/login"
    assert anon.post("/api/videos", content=b"x").status_code == 401
    assert anon.get("/health/ready").status_code == 200


def test_paginas_vazias_abrem_com_cabecalhos(web):
    for path in PAGES:
        response = web.get(path)
        assert response.status_code == 200, path
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert "style=" not in response.text and "segredo-teste" not in response.text


def test_login_limita_tentativas(anon, db):
    set_password(db, "ana", PASSWORD)
    codes = [login(anon, "errada").status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_cookie_e_sessao(web, db):
    cookie = login(web).headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert web.cookies["tp_session"] not in [s.token_hash for s in db.query(UserSession)]
    web.csrf = db.query(UserSession).order_by(UserSession.created_at.desc()).first().csrf_token
    web.submit("/logout")
    assert web.get("/").status_code == 303


def test_csrf_e_origem(web, video):
    path = f"/videos/{video.id}/delete"
    assert web.post(path, data={}).status_code == 403
    assert web.post(path, data={"csrf_token": web.csrf}, headers={"Origin": "https://mau.test"}).status_code == 403
    assert web.post("/api/videos", content=b"x").status_code == 403
    assert "access-control-allow-origin" not in web.get("/", headers={"Origin": "https://mau.test"}).headers


def test_host_desconhecido(web):
    assert web.get("/", headers={"Host": "mau.test"}).status_code == 400


def test_fluxo_manual_completo(web, db, publisher, make_video):
    headers = {"X-CSRF-Token": web.csrf, "X-Filename": "f%C3%A9rias.mp4"}
    data = make_video().read_bytes()
    response = web.post("/api/videos", content=data, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"] == "férias.mp4" and body["codec"] == "h264"
    part = web.get(f"/videos/{body['id']}/file", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.content == data[:100]
    assert web.get(f"/videos/{body['id']}/thumb").headers["content-type"] == "image/jpeg"

    created = web.submit("/posts", action="schedule", video_id=body["id"], title="Praia <b>", caption="Sol #verao",
                         publishing_mode="MANUAL", **when())
    detail = created.headers["location"]
    page = web.get(detail).text
    assert "Agendado" in page and "Praia &lt;b&gt;" in page and "Praia <b>" not in page
    for path in ("/queue", "/calendar?view=week&day=" + when()["day"], "/history", "/"):
        assert "Praia" in web.get(path).text, path

    post = db.query(ScheduledPost).one()
    post.scheduled_at = utcnow()
    db.commit()
    run_cycle(publisher)
    assert "Precisa de você" in web.get("/").text and "Já publiquei" in web.get(detail).text
    web.submit(detail + "/manual-done")
    page = web.get(detail).text
    assert "Publicado por você" in page
    assert web.get(detail, headers={"HX-Request": "true"}).text.lstrip().startswith("<section")


def test_upload_acima_do_limite_e_arquivo_falso(web, db):
    headers = {"X-CSRF-Token": web.csrf}
    web.submit("/settings/preferences", timezone="America/Bahia", upload_max_mb="1")
    big = b"x" * (1024 * 1024 + 1)
    assert web.post("/api/videos", content=big, headers=headers).status_code == 413
    assert web.post("/api/videos", content=iter([big]), headers=headers).status_code == 413
    assert web.post("/api/videos", content=b"nada", headers=headers).status_code == 422
    assert db.query(Video).count() == 0


def test_direct_post_pela_tela(web, db, fake, publisher, video, account):
    panel = web.get("/posts/options?publishing_mode=DIRECT_POST", headers={"HX-Request": "true"}).text
    assert "Conta Teste" in panel and "Música" in panel
    assert " checked" not in panel and " selected" not in panel
    assert re.findall(r'<option value="([A-Z_]+)"', panel) == ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"]
    base = dict(action="schedule", video_id=str(video.id), title="t", caption="c", publishing_mode="DIRECT_POST", **when())
    refused = web.submit("/posts", **base)
    assert refused.status_code == 422 and "Escolha quem pode ver" in refused.text and db.query(ScheduledPost).count() == 0
    done = web.submit("/posts", **base, privacy_level="SELF_ONLY", allow_comment="true", consent="true")
    assert done.status_code == 303
    post = db.query(ScheduledPost).one()
    assert post.disable_comment is False and post.disable_stitch is True
    post.scheduled_at = utcnow()
    db.commit()
    run_cycle(publisher)
    run_cycle(publisher)
    assert "Publicação confirmada pelo TikTok." in web.get(f"/posts/{post.id}").text


def test_editar_e_cancelar(web, db, video):
    base = dict(video_id=str(video.id), publishing_mode="MANUAL", **when())
    path = web.submit("/posts", action="schedule", caption="antes", **base).headers["location"]
    assert "antes" in web.get(path + "/edit").text
    web.submit(path, action="schedule", caption="depois", **base)
    assert "antes → depois" in web.get(path).text
    assert "Agendamento cancelado" in web.get(web.submit(path + "/cancel").headers["location"]).text
    assert web.submit(path + "/cancel", back="//mau.test").headers["location"] == path


def test_oauth_valida_state(web, db, fake):
    url = urlparse(web.get("/oauth/tiktok/start").headers["location"])
    query = parse_qs(url.query)
    assert url.netloc == "www.tiktok.com" and "video.publish" in query["scope"][0] and "client_secret" not in query
    web.get("/oauth/tiktok/callback?code=c&state=errado")
    assert db.query(TikTokAccount).count() == 0
    web.get("/oauth/tiktok/callback?code=c&state=" + query["state"][0])  # o state errado já consumiu este
    assert db.query(TikTokAccount).count() == 0
    state = parse_qs(urlparse(web.get("/oauth/tiktok/start").headers["location"]).query)["state"][0]
    web.get(f"/oauth/tiktok/callback?code=c&state={state}")
    assert "Conta conectada" in web.get("/settings").text and db.query(TikTokAccount).count() == 1


def test_midia_assinada(anon, video):
    expires = int(time.time()) + 60
    good = f"/media/{video.id}/{expires}/{sign_media(str(video.id), expires)}/{video.stored_filename}"
    response = anon.get(good)
    assert response.status_code == 200 and len(response.content) == 5000 and response.headers["content-type"] == "video/mp4"
    head = anon.head(good)
    assert head.headers["content-length"] == "5000" and head.content == b""
    assert anon.get(good.replace(str(expires), str(expires + 1), 1)).status_code == 403


def test_webhook_de_remocao(anon, db, account):
    body = json.dumps({"client_key": "chave-teste", "event": "authorization.removed", "user_openid": "open-1",
                       "create_time": 1, "content": "{\"reason\":1}"}).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(b"segredo-teste", stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    assert anon.post("/webhooks/tiktok", content=body).status_code == 401
    assert anon.post("/webhooks/tiktok", content=body + b" ", headers={"TikTok-Signature": f"t={stamp},s={signature}"}).status_code == 401
    assert anon.post("/webhooks/tiktok", content=body, headers={"TikTok-Signature": f"t={stamp},s={signature}"}).status_code == 200
    db.refresh(account)
    assert account.connection_status == "EXPIRED"


def test_paginas_com_todos_os_estados(web, due_post):
    for i, status in enumerate(["DRAFT", "SCHEDULED", "READY", "PROCESSING", "PUBLISHING", "PUBLISHED", "FAILED",
                                "CANCELLED", "MANUAL_ACTION_REQUIRED", "RETRY_PENDING"]):
        post = due_post(status=status, publish_id=f"p{i}", retry_safe=True, last_error="e")
        assert web.get(f"/posts/{post.id}").status_code == 200
    for path in PAGES + ["/history?group=failures&status=FAILED&start=&end=", "/history?page=abc"]:
        assert web.get(path).status_code == 200, path
