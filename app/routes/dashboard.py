from fastapi import APIRouter

from app.routes.common import CtxDep
from app.services import history_service
from app.services.settings_service import scheduler_state
from app.services.storage_service import get_storage
from app.services.tiktok_service import active_account

router = APIRouter()


@router.get("/")
def dashboard(ctx: CtxDep):
    template = "components/dashboard_body.html" if ctx.is_htmx else "dashboard.html"
    return ctx.render(template, d=history_service.dashboard(ctx.db), scheduler=scheduler_state(ctx.db),
                      storage=get_storage().health(), account=active_account(ctx.db))
