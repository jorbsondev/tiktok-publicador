from fastapi import APIRouter

from app.routes.common import CtxDep
from app.services import scheduling_service

router = APIRouter()


@router.get("/queue")
def queue(ctx: CtxDep):
    template = "components/queue_table.html" if ctx.is_htmx else "queue.html"
    return ctx.render(template, posts=scheduling_service.queue_posts(ctx.db))
