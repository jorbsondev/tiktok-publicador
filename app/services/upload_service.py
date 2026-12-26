import uuid
from pathlib import Path, PurePath

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import ScheduledPost, Video
from app.services import video_validation_service as validation
from app.services.errors import DomainError, NotFoundError
from app.services.storage_service import Storage


def clean_filename(name: str) -> str:
    name = PurePath(name.replace("\\", "/")).name
    name = "".join(c for c in name if c.isprintable()).strip()
    return name[-255:] or "video"


def new_temp_path(storage: Storage) -> Path:
    return storage.temp_dir / f"{uuid.uuid4().hex}.part"


def register_upload(db: Session, storage: Storage, temp: Path, filename: str) -> Video:
    """Valida o temporário, move para o armazenamento e cadastra."""
    thumb = temp.with_suffix(".jpg")
    saved: list[str] = []
    try:
        size = temp.stat().st_size
        if size == 0:
            raise DomainError("O arquivo está vazio.")
        info = validation.probe(temp)
        video_id = uuid.uuid4()
        stored = f"{video_id.hex}.{info.container}"
        key, thumb_key = f"videos/{stored}", None
        if validation.make_thumbnail(temp, thumb, info.duration):
            thumb_key = f"thumbs/{video_id.hex}.jpg"
            storage.put_file(thumb, thumb_key)
            saved.append(thumb_key)
        storage.put_file(temp, key)
        saved.append(key)
        video = Video(
            id=video_id, filename=clean_filename(filename), stored_filename=stored, storage_path=key,
            thumbnail_path=thumb_key, mime_type=info.mime_type, file_size=size, duration=info.duration,
            width=info.width, height=info.height, codec=info.codec, fps=info.fps,
            validation_issues=validation.tiktok_issues(info, size),
        )
        db.add(video)
        db.commit()
        return video
    except Exception:
        db.rollback()
        for key in saved:
            storage.delete(key)
        raise
    finally:
        temp.unlink(missing_ok=True)
        thumb.unlink(missing_ok=True)


def get_video(db: Session, video_id: uuid.UUID) -> Video:
    video = db.get(Video, video_id)
    if video is None:
        raise NotFoundError("Vídeo não encontrado.")
    return video


def list_videos(db: Session) -> list[Video]:
    return list(db.scalars(select(Video).order_by(Video.created_at.desc())))


def delete_video(db: Session, storage: Storage, video_id: uuid.UUID) -> None:
    video = db.get(Video, video_id, with_for_update=True)
    if video is None:
        raise NotFoundError("Vídeo não encontrado.")
    if db.scalar(select(func.count()).where(ScheduledPost.video_id == video_id)):
        raise DomainError("Este vídeo tem publicações no histórico e não pode ser excluído.")
    keys = [k for k in (video.storage_path, video.thumbnail_path) if k]
    db.delete(video)
    db.commit()
    for key in keys:
        storage.delete(key)
