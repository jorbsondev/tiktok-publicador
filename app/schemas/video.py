import uuid

from pydantic import BaseModel, ConfigDict


class VideoOut(BaseModel):
    """Resposta do upload."""
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    filename: str
    mime_type: str
    file_size: int
    duration: float
    width: int
    height: int
    codec: str
    fps: float
    validation_issues: list[str]
