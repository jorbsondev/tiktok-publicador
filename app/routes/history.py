from urllib.parse import urlencode

from fastapi import APIRouter
from pydantic import ValidationError

from app.routes.common import CtxDep
from app.schemas.publication import HistoryFilter
from app.services import history_service

router = APIRouter()


@router.get("/history")
def history(ctx: CtxDep):
    try:
        f = HistoryFilter.model_validate(dict(ctx.request.query_params))
    except ValidationError:
        f = HistoryFilter()
    posts, more = history_service.search(ctx.db, ctx.tz, f.start, f.end, f.status, f.group, f.page)
    base = urlencode({k: v for k, v in f.model_dump(mode="json", exclude={"page"}).items() if v})
    return ctx.render("components/history_table.html" if ctx.is_htmx else "history.html",
                      posts=posts, more=more, f=f, base=base,
                      groups={k: label for k, (label, _) in history_service.GROUPS.items()})
