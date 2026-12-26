import uuid
from datetime import date, time

from pydantic import BaseModel, field_validator, model_validator

from app.database.models import PublishingMode

CAPTION_MAX_UTF16 = 2200


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


class PostInput(BaseModel):
    """Formulário de agendamento."""
    video_id: uuid.UUID
    title: str = ""
    caption: str = ""
    day: date | None = None
    hour: time | None = None
    publishing_mode: PublishingMode = PublishingMode.MANUAL
    privacy_level: str | None = None
    allow_comment: bool = False
    allow_duet: bool = False
    allow_stitch: bool = False
    is_aigc: bool = False
    commercial_content_disclosure: bool = False
    brand_organic: bool = False
    brand_content: bool = False
    consent: bool = False

    @field_validator("day", "hour", "privacy_level", mode="before")
    @classmethod
    def _blank(cls, v):
        return None if v == "" else v

    @field_validator("title", "caption")
    @classmethod
    def _text(cls, v: str) -> str:
        return v.replace("\r\n", "\n").replace("\x00", "").strip()

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        if len(v) > 200:
            raise ValueError("O título deve ter até 200 caracteres.")
        return v

    @field_validator("caption")
    @classmethod
    def _caption(cls, v: str) -> str:
        if utf16_len(v) > CAPTION_MAX_UTF16:
            raise ValueError(f"A legenda passa do limite de {CAPTION_MAX_UTF16} caracteres do TikTok.")
        return v

    @model_validator(mode="after")
    def _brands(self):
        if not self.commercial_content_disclosure:
            self.brand_organic = self.brand_content = False
        return self
