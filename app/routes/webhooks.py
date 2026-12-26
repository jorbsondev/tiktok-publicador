import json
import logging

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app.config import get_settings
from app.routes.common import get_tiktok
from app.utils.security import webhook_signature_valid

router = APIRouter(prefix="/webhooks")
logger = logging.getLogger(__name__)
MAX_BODY = 64 * 1024


@router.post("/tiktok")
async def tiktok(request: Request):
    """Os eventos de publicação documentados são do Video Kit; aqui só interessa a remoção da autorização."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return Response(status_code=413)
    s = get_settings()
    if not webhook_signature_valid(request.headers.get("tiktok-signature", ""), body, s.tiktok_client_secret):
        return Response(status_code=401)
    try:
        event = json.loads(body)
    except ValueError:
        return Response(status_code=400)
    if not isinstance(event, dict) or event.get("client_key") != s.tiktok_client_key:
        return Response(status_code=400)
    logger.info("Webhook do TikTok", extra={"event": event.get("event")})
    if event.get("event") == "authorization.removed" and event.get("user_openid"):
        await run_in_threadpool(get_tiktok().authorization_removed, str(event["user_openid"]))
    return Response(status_code=200)
