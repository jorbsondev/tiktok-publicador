from datetime import date

from pydantic import BaseModel, field_validator

from app.database.models import PostStatus


class HistoryFilter(BaseModel):
    start: date | None = None
    end: date | None = None
    status: PostStatus | None = None
    group: str | None = None
    page: int = 1

    @field_validator("*", mode="before")
    @classmethod
    def _blank(cls, v, info):
        return cls.model_fields[info.field_name].default if v == "" else v

    @field_validator("page")
    @classmethod
    def _page(cls, v: int) -> int:
        return max(1, min(v, 10_000))
