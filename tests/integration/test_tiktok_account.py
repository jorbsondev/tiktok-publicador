import threading
from datetime import timedelta

import httpx
import pytest

from app.database.models import TikTokAccount
from app.integrations.tiktok.exceptions import TikTokAPIError, TikTokTransportError
from app.services.errors import DomainError
from app.utils.datetime_utils import utcnow
from app.utils.security import decrypt


def test_conectar_guarda_tokens_cifrados_e_perfil(db, fake, tiktok):
    tiktok.connect("codigo")
    row = db.query(TikTokAccount).one()
    assert row.connection_status == "CONNECTED" and row.nickname == "Conta Teste" and row.username is None
    assert "token-2" not in row.access_token_encrypted and decrypt(row.access_token_encrypted) == "token-2"
    assert "video.publish" in row.scope_list


def test_renovacao_concorrente_gasta_um_refresh_token(db, fake, tiktok, account):
    account.access_token_expires_at = utcnow()
    db.commit()
    tokens = []
    threads = [threading.Thread(target=lambda: tokens.append(tiktok.access_token())) for _ in range(4)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert tokens == ["token-2"] * 4 and fake.count("token") == 1


def test_falha_do_servidor_na_renovacao_nao_desconecta(db, fake, tiktok, account):
    account.access_token_expires_at = utcnow()
    db.commit()
    fake.on("token", httpx.Response(503, text="indisponível"))
    with pytest.raises(TikTokAPIError):
        tiktok.access_token()
    db.refresh(account)
    assert account.connection_status == "CONNECTED"


def test_desconectar_revoga_e_apaga(db, fake, tiktok, account):
    assert tiktok.disconnect() is True
    db.refresh(account)
    assert account.access_token_encrypted is None and account.connection_status == "DISCONNECTED"
    assert fake.count("revoke") == 1


def test_nao_desconecta_com_envio_em_andamento(tiktok, due_post):
    due_post(status="PUBLISHING")
    with pytest.raises(DomainError):
        tiktok.disconnect()


def test_perfil_de_outra_conta_substitui_a_anterior(db, fake, tiktok, account):
    fake.on("token", httpx.Response(200, json={
        "access_token": "a", "refresh_token": "b", "expires_in": 7200, "refresh_expires_in": 9999, "open_id": "open-2",
        "scope": "user.info.basic"}))
    tiktok.connect("c")
    db.expire_all()
    assert account.connection_status == "DISCONNECTED" and account.access_token_encrypted is None


def test_cliente_distingue_enviado_de_nao_enviado(fake, tiktok):
    for error, sent in ((httpx.ConnectError("x"), False), (httpx.ReadTimeout("x"), True), (httpx.Response(200, text="?"), True)):
        fake.on("user", error)
        with pytest.raises(TikTokTransportError) as caught:
            tiktok.client.api("GET", "user/info/", "t")
        assert caught.value.sent is sent


def test_refresh_vencido(db, tiktok, account):
    account.access_token_expires_at = account.refresh_token_expires_at = utcnow() - timedelta(days=1)
    db.commit()
    with pytest.raises(Exception, match="expirou"):
        tiktok.access_token()
