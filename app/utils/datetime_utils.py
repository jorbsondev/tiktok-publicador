"""UTC no banco, fuso do usuário na tela."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def local_to_utc(day: date, hour: time, tz: str) -> datetime:
    local = datetime.combine(day, hour, tzinfo=ZoneInfo(tz))
    utc = local.astimezone(timezone.utc)
    if utc.astimezone(ZoneInfo(tz)).replace(tzinfo=None) != local.replace(tzinfo=None):
        raise ValueError("Esse horário não existe no fuso configurado (mudança de horário de verão).")
    return utc


def to_local(value: datetime, tz: str) -> datetime:
    return value.astimezone(ZoneInfo(tz))


def day_bounds(day: date, tz: str) -> tuple[datetime, datetime]:
    """Início do dia e início do dia seguinte, em UTC."""
    zone = ZoneInfo(tz)
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
