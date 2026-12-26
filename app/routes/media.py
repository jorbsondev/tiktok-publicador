import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Video
from app.routes.common import serve_object
from app.services.storage_service import get_storage
from app.utils.security import media_signature_valid

router = APIRouter()


@router.api_route("/media/{video_id}/{expires}/{signature}/{name}", methods=["GET", "HEAD"])
def media(video_id: uuid.UUID, expires: int, signature: str, name: str, request: Request,
          db: Annotated[Session, Depends(get_db)]):
    """Endereço temporário e assinado para o PULL_FROM_URL. Nunca redireciona: o TikTok recusa 3xx."""
    if not media_signature_valid(str(video_id), expires, signature):
        return Response(status_code=403)
    video = db.get(Video, video_id)
    if video is None or name != video.stored_filename:
        return Response(status_code=404)
    path, mime = video.storage_path, video.mime_type
    db.close()  # não prende a conexão durante o download
    return serve_object(request, get_storage(), path, mime, cache="no-store")
