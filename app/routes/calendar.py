import calendar as cal
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter

from app.routes.common import CtxDep
from app.services import scheduling_service
from app.utils.datetime_utils import to_local, utcnow

router = APIRouter()
MONTHS = ("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro").split()
WEEKDAYS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def _shift_month(day: date, delta: int) -> date:
    index = day.year * 12 + day.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)


@router.get("/calendar")
def calendar(ctx: CtxDep, view: Literal["month", "week", "day"] = "month", day: str = ""):
    today = to_local(utcnow(), ctx.tz).date()
    try:
        current = date.fromisoformat(day) if day else today
    except ValueError:
        current = today
    if not 2000 <= current.year <= 2100:
        current = today
    if view == "month":
        days = [d for week in cal.Calendar().monthdatescalendar(current.year, current.month) for d in week]
        previous, following = _shift_month(current, -1), _shift_month(current, 1)
        title = f"{MONTHS[current.month - 1]} de {current.year}"
    elif view == "week":
        start = current - timedelta(days=current.weekday())
        days = [start + timedelta(days=i) for i in range(7)]
        previous, following = current - timedelta(days=7), current + timedelta(days=7)
        title = f"{days[0]:%d/%m} a {days[-1]:%d/%m/%Y}"
    else:
        days = [current]
        previous, following = current - timedelta(days=1), current + timedelta(days=1)
        title = f"{WEEKDAYS[current.weekday()]}, {current.day} de {MONTHS[current.month - 1]} de {current.year}"
    events = defaultdict(list)
    for post in scheduling_service.posts_between(ctx.db, days[0], days[-1], ctx.tz):
        events[to_local(post.scheduled_at, ctx.tz).date()].append(post)
    return ctx.render("components/calendar_body.html" if ctx.is_htmx else "calendar.html",
                      view=view, current=current, today=today, days=days, events=events, title=title,
                      previous=previous, following=following, weekdays=WEEKDAYS)
