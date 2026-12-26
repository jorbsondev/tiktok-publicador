"""PostgreSQL real e TikTok simulado. Nenhum teste acessa a internet.

Usa TEST_DATABASE_URL, cujos dados são APAGADOS, ou o PostgreSQL embutido (pgserver).
"""
import os
import shutil
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path

from cryptography.fernet import Fernet

_TMP = Path(tempfile.mkdtemp(prefix="tkpub-"))
_server = None
_url = os.environ.get("TEST_DATABASE_URL")
if not _url:
    import pgserver
    (_TMP / "pg").mkdir()
    _server = pgserver.get_server(_TMP / "pg")
    _url = _server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)

os.environ.update({
    "APP_ENV": "test", "APP_SECRET_KEY": "s" * 48, "APP_BASE_URL": "http://testserver", "DATABASE_URL": _url,
    "TIKTOK_ACCESS_TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "TIKTOK_CLIENT_KEY": "chave-teste", "TIKTOK_CLIENT_SECRET": "segredo-teste",
    "TIKTOK_REDIRECT_URI": "https://exemplo.test/oauth/tiktok/callback",
    "TIKTOK_DIRECT_POST_ENABLED": "true", "TIKTOK_DRAFT_UPLOAD_ENABLED": "true", "TIKTOK_APP_AUDITED": "true",
    "TIKTOK_TRANSFER_METHOD": "auto", "TIKTOK_VERIFIED_URL_PREFIX": "", "TIKTOK_EXTRA_SCOPES": "",
    "STORAGE_TYPE": "local", "STORAGE_PATH": str(_TMP / "storage"), "UPLOAD_MAX_SIZE_MB": "20",
    "APP_TIMEZONE": "America/Bahia", "SCHEDULER_MAX_DELAY_MINUTES": "1440", "LOG_LEVEL": "WARNING",
})

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import ROOT, get_settings  # noqa: E402
from app.database.base import Base  # noqa: E402
from app.database.connection import get_engine, get_session_factory  # noqa: E402
from app.database.models import ScheduledPost, TikTokAccount, Video  # noqa: E402
from app.integrations.tiktok.client import TikTokClient  # noqa: E402
from app.services.publishing_service import PublishingService  # noqa: E402
from app.services.storage_service import get_storage  # noqa: E402
from app.services.tiktok_service import TikTokService  # noqa: E402
from app.utils.datetime_utils import utcnow  # noqa: E402
from app.utils.security import encrypt, limiter  # noqa: E402
from tests.fake_tiktok import FakeTikTok  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _database():
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    yield
    get_engine().dispose()
    if _server:
        _server.cleanup()
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _clean():
    limiter.reset()
    yield
    with get_engine().begin() as c:
        c.execute(text("TRUNCATE " + ", ".join(Base.metadata.tables) + " CASCADE"))


@pytest.fixture
def db():
    with get_session_factory()() as session:
        yield session


@pytest.fixture
def settings(monkeypatch):
    """Altera configurações só durante o teste."""
    def change(**values):
        for key, value in values.items():
            monkeypatch.setattr(get_settings(), key, value)
    return change


@pytest.fixture
def fake():
    return FakeTikTok()


@pytest.fixture
def tiktok(fake):
    return TikTokService(get_session_factory(), TikTokClient(fake.transport))


@pytest.fixture
def publisher(tiktok):
    return PublishingService(get_session_factory(), get_storage(), tiktok, sleep=lambda _: None)


@pytest.fixture
def account(db):
    row = TikTokAccount(
        open_id="open-1", nickname="Conta Teste", scopes="user.info.basic,video.publish,video.upload",
        access_token_encrypted=encrypt("token-1"), refresh_token_encrypted=encrypt("refresh-1"),
        access_token_expires_at=utcnow() + timedelta(hours=2), refresh_token_expires_at=utcnow() + timedelta(days=180),
        connection_status="CONNECTED")
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def video(db):
    """Vídeo cadastrado, com bytes quaisquer: os testes do worker não dependem do FFmpeg."""
    import uuid
    vid = uuid.uuid4()
    storage = get_storage()
    temp = storage.temp_dir / f"{vid}.part"
    temp.write_bytes(b"v" * 5000)
    storage.put_file(temp, f"videos/{vid.hex}.mp4")
    row = Video(id=vid, filename="meu vídeo.mp4", stored_filename=f"{vid.hex}.mp4", storage_path=f"videos/{vid.hex}.mp4",
                mime_type="video/mp4", file_size=5000, duration=12.0, width=1080, height=1920, codec="h264", fps=30.0,
                validation_issues=[])
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def due_post(db, video, account):
    """Publicação já vencida e consentida, pronta para o worker."""
    def make(mode="DIRECT_POST", **extra):
        values = dict(video_id=video.id, title="Título", caption="Olá #teste", scheduled_at=utcnow() - timedelta(minutes=1),
                      status="SCHEDULED", publishing_mode=mode, consent_at=utcnow(), account_id=account.id)
        if mode == "DIRECT_POST":
            values.update(privacy_level="SELF_ONLY", disable_comment=True, disable_duet=True, disable_stitch=True)
        row = ScheduledPost(**{**values, **extra})
        db.add(row)
        db.commit()
        return row
    return make


@pytest.fixture(scope="session")
def make_video(tmp_path_factory):
    """Gera um vídeo real com FFmpeg."""
    def make(name="v.mp4", size="360x640", fps=30, seconds=1, codec="libx264"):
        path = tmp_path_factory.mktemp("media") / name
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate={fps}:duration={seconds}",
                        "-c:v", codec, "-pix_fmt", "yuv420p", str(path)], check=True)
        return path
    return make
