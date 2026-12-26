"""Preferências da tela de configurações, sinal de vida do scheduler e disponibilidade dos modos."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.models import AppSetting, PublishingMode, TikTokAccount
from app.services.errors import DomainError
from app.utils.datetime_utils import utcnow


def _get(db: Session, key: str, default=None):
    row = db.get(AppSetting, key, populate_existing=True)
    return default if row is None else row.value


def _set(db: Session, key: str, value) -> None:
    stmt = insert(AppSetting).values(key=key, value=value)
    db.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"value": value, "updated_at": utcnow()}))


def get_timezone(db: Session) -> str:
    return _get(db, "timezone", get_settings().app_timezone)


def get_upload_limit_mb(db: Session) -> int:
    ceiling = get_settings().upload_max_size_mb
    return min(_get(db, "upload_max_mb", ceiling), ceiling)


def save_preferences(db: Session, timezone: str, upload_max_mb: int) -> None:
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DomainError("Fuso horário desconhecido.") from exc
    ceiling = get_settings().upload_max_size_mb
    if not 1 <= upload_max_mb <= ceiling:
        raise DomainError(f"O limite de upload deve ficar entre 1 e {ceiling} MB.")
    _set(db, "timezone", timezone)
    _set(db, "upload_max_mb", upload_max_mb)
    db.commit()


def beat(db: Session, error: str | None = None) -> None:
    _set(db, "scheduler_heartbeat", {"at": utcnow().isoformat(), "error": error})
    db.commit()


@dataclass
class SchedulerState:
    running: bool
    last_seen: datetime | None
    error: str | None


def scheduler_state(db: Session) -> SchedulerState:
    data = _get(db, "scheduler_heartbeat")
    if not data:
        return SchedulerState(False, None, None)
    seen = datetime.fromisoformat(data["at"])
    # Um upload grande renova o sinal a cada bloco enviado.
    limit = max(180, get_settings().scheduler_interval_seconds * 4)
    return SchedulerState(utcnow() - seen < timedelta(seconds=limit), seen, data.get("error"))


@dataclass
class Capability:
    available: bool
    reason: str = ""


def capability(mode: str, account: TikTokAccount | None) -> Capability:
    """Diz se um modo pode ser usado agora e, se não, por quê."""
    s = get_settings()
    if mode == PublishingMode.MANUAL:
        return Capability(True)
    if mode == PublishingMode.DIRECT_POST:
        enabled, scope, name = s.tiktok_direct_post_enabled, "video.publish", "Direct Post"
    else:
        enabled, scope, name = s.tiktok_draft_upload_enabled, "video.upload", "Envio de rascunho"
    if not s.oauth_configured:
        return Capability(False, "As credenciais do aplicativo TikTok não estão configuradas no servidor.")
    if not enabled:
        return Capability(False, f"{name} está desabilitado no servidor até a aprovação do escopo {scope}.")
    if mode == PublishingMode.DIRECT_POST and s.is_production and not s.tiktok_app_audited:
        return Capability(False, "Direct Post fica bloqueado em produção até a aprovação na auditoria do TikTok.")
    if account is None:
        return Capability(False, "Nenhuma conta do TikTok conectada.")
    if account.connection_status != "CONNECTED":
        return Capability(False, "A autorização da conta expirou. Conecte novamente.")
    if scope not in account.scope_list:
        return Capability(False, f"A conta não concedeu o escopo {scope}. Conecte novamente e autorize.")
    return Capability(True)
