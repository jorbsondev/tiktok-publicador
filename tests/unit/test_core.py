import json
import logging
import time
from datetime import date, time as dtime, timezone

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.database.models import PostStatus as S
from app.integrations.tiktok.transfer import MIB, plan_chunks
from app.schemas.scheduled_post import PostInput
from app.services.state_machine import LABELS, TRANSITIONS
from app.services.upload_service import clean_filename
from app.services.video_validation_service import VideoInfo, tiktok_issues
from app.utils import security
from app.utils.datetime_utils import day_bounds, local_to_utc
from app.utils.logging import JsonFormatter


def test_bahia_e_convertida_para_utc():
    assert local_to_utc(date(2027, 1, 10), dtime(21, 30), "America/Bahia").isoformat() == "2027-01-11T00:30:00+00:00"


def test_horario_inexistente_por_horario_de_verao_e_recusado():
    with pytest.raises(ValueError):
        local_to_utc(date(2027, 3, 14), dtime(2, 30), "America/New_York")


def test_limites_do_dia_local():
    start, end = day_bounds(date(2027, 1, 10), "America/Bahia")
    assert start.astimezone(timezone.utc).hour == 3 and (end - start).total_seconds() == 86400


def test_estados_terminais_e_tabela_completa():
    assert set(TRANSITIONS) == set(S) == set(LABELS)
    for terminal in (S.PUBLISHED, S.CANCELLED, S.UPLOADED_TO_INBOX):
        assert not TRANSITIONS[terminal]
    assert S.PUBLISHED not in TRANSITIONS[S.SCHEDULED] | TRANSITIONS[S.MANUAL_ACTION_REQUIRED]


@pytest.mark.parametrize("size", [1, 5 * MIB, 64 * MIB, 64 * MIB + 1, 99 * MIB + 7, 4096 * MIB])
def test_blocos_respeitam_os_limites_da_api(size):
    chunk, count = plan_chunks(size)
    last = size - chunk * (count - 1)
    assert count == size // chunk and 1 <= count <= 1000
    assert chunk <= last <= 128 * MIB
    if size > 64 * MIB:
        assert count > 1 and 5 * MIB <= chunk <= 64 * MIB


def info(**kw):
    return VideoInfo(**{**dict(container="mp4", codec="h264", width=1080, height=1920, duration=30, fps=30), **kw})


def test_video_recomendado_nao_tem_problemas():
    assert tiktok_issues(info(), 1000) == [] == tiktok_issues(info(fps=59.94), 1000)


@pytest.mark.parametrize("change", [dict(codec="av1"), dict(fps=15), dict(fps=120), dict(width=200), dict(height=5000),
                                    dict(duration=601)])
def test_video_fora_dos_requisitos(change):
    assert len(tiktok_issues(info(**change), 1000)) == 1


def test_arquivo_acima_do_limite():
    assert tiktok_issues(info(), 4097 * MIB)


def test_legenda_conta_unidades_utf16():
    vid = "00000000-0000-0000-0000-000000000001"
    PostInput(video_id=vid, caption="😀" * 1100)
    with pytest.raises(ValidationError):
        PostInput(video_id=vid, caption="😀" * 1101)


def test_marcas_sao_ignoradas_sem_a_divulgacao():
    data = PostInput(video_id="00000000-0000-0000-0000-000000000001", brand_content=True)
    assert data.brand_content is False


@pytest.mark.parametrize("raw,clean", [("../../etc/passwd", "passwd"), ("C:\\a\\b.mp4", "b.mp4"), ("\x00\n", "video")])
def test_nome_do_arquivo_e_limpo(raw, clean):
    assert clean_filename(raw) == clean


def test_token_e_cifrado_e_senha_usa_argon2():
    assert "segredo" not in security.encrypt("segredo") and security.decrypt(security.encrypt("segredo")) == "segredo"
    hashed = security.hash_password("uma senha longa")
    assert hashed.startswith("$argon2id$")
    assert security.verify_password(hashed, "uma senha longa") and not security.verify_password(hashed, "outra")
    assert not security.verify_password(None, "x")


def test_assinatura_de_midia():
    soon = int(time.time()) + 60
    good = security.sign_media("a", soon)
    assert security.media_signature_valid("a", soon, good)
    assert not security.media_signature_valid("b", soon, good)
    assert not security.media_signature_valid("a", soon + 1, good)
    assert not security.media_signature_valid("a", 1, security.sign_media("a", 1))


def test_limitador():
    limiter = security.RateLimiter()
    assert [limiter.allow("x", 2, 60) for _ in range(3)] == [True, True, False]
    assert limiter.allow("y", 2, 60)


def test_logs_sao_json_sem_credenciais():
    record = logging.LogRecord("x", 20, "", 1, 'Bearer abc123 access_token="zzz" client_secret=qqq upload_token=www', (), None)
    out = JsonFormatter().format(record)
    json.loads(out)
    assert not any(s in out for s in ("abc123", "zzz", "qqq", "www"))


def base(**kw):
    s = get_settings()
    return {**dict(_env_file=None, app_secret_key="s" * 40, database_url="x",
                   tiktok_access_token_encryption_key=s.tiktok_access_token_encryption_key,
                   tiktok_transfer_method="auto"), **kw}


def test_producao_exige_https_e_segredo_forte():
    with pytest.raises(ValidationError):
        Settings(**base(app_env="production", app_base_url="http://x.com"))
    with pytest.raises(ValidationError):
        Settings(**base(app_secret_key="curto"))
    assert Settings(**base(app_env="production", app_base_url="https://x.com")).secure_cookies


def test_metodo_de_transferencia():
    assert Settings(**base()).transfer_method == "FILE_UPLOAD"
    assert Settings(**base(tiktok_verified_url_prefix="https://x.com/media/")).transfer_method == "PULL_FROM_URL"
    with pytest.raises(ValidationError):
        Settings(**base(tiktok_transfer_method="PULL_FROM_URL"))
