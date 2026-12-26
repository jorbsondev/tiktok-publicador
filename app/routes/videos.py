import uuid
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from starlette.requests import ClientDisconnect

from app.routes.common import Ctx, CtxDep, FormDep, csrf_header, serve_object
from app.schemas.video import VideoOut
from app.services import upload_service
from app.services.settings_service import get_upload_limit_mb
from app.services.storage_service import get_storage
from app.utils.security import limiter

router = APIRouter()


@router.get("/videos")
def videos(ctx: CtxDep):
    return ctx.render("videos.html", videos=upload_service.list_videos(ctx.db))


@router.get("/videos/upload")
def upload_page(ctx: CtxDep):
    return ctx.render("upload.html", limit_mb=get_upload_limit_mb(ctx.db))


@router.post("/api/videos")
async def upload(request: Request, ctx: Annotated[Ctx, Depends(csrf_header)]):
    """Recebe o arquivo como corpo bruto e grava em blocos, sem carregar o vídeo na memória."""
    if not limiter.allow(f"upload:{ctx.session.user_id}", 60, 3600):
        return JSONResponse({"detail": "Muitos envios em pouco tempo. Aguarde alguns minutos."}, 429)
    limit_mb = await run_in_threadpool(get_upload_limit_mb, ctx.db)
    limit = limit_mb * 1024**2
    too_large = JSONResponse({"detail": f"O arquivo passa do limite de {limit_mb} MB."}, 413)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return too_large
    storage = get_storage()
    temp = upload_service.new_temp_path(storage)
    received, done = 0, False
    try:
        with temp.open("wb") as target:
            buffer = bytearray()
            async for chunk in request.stream():
                received += len(chunk)
                if received > limit:
                    return too_large
                buffer += chunk
                if len(buffer) >= 1024**2:
                    await run_in_threadpool(target.write, bytes(buffer))
                    buffer.clear()
            await run_in_threadpool(target.write, bytes(buffer))
        done = True
    except ClientDisconnect:
        return Response(status_code=499)
    finally:
        if not done:
            temp.unlink(missing_ok=True)
    name = unquote(request.headers.get("x-filename", "video"))
    video = await run_in_threadpool(upload_service.register_upload, ctx.db, storage, temp, name)
    return VideoOut.model_validate(video)


@router.get("/videos/{video_id}/file")
def video_file(video_id: uuid.UUID, request: Request, ctx: CtxDep, download: bool = False):
    video = upload_service.get_video(ctx.db, video_id)
    return serve_object(request, get_storage(), video.storage_path, video.mime_type,
                        video.filename if download else None)


@router.get("/videos/{video_id}/thumb")
def video_thumb(video_id: uuid.UUID, request: Request, ctx: CtxDep):
    video = upload_service.get_video(ctx.db, video_id)
    if not video.thumbnail_path:
        return Response(status_code=404)
    return serve_object(request, get_storage(), video.thumbnail_path, "image/jpeg")


@router.post("/videos/{video_id}/delete")
def delete_video(video_id: uuid.UUID, ctx: CtxDep, form: FormDep):
    return ctx.action(lambda: upload_service.delete_video(ctx.db, get_storage(), video_id),
                      "Vídeo excluído.", "/videos")
