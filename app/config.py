"""Configuração por variáveis de ambiente."""
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore", hide_input_in_errors=True
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_secret_key: str = Field(min_length=32, repr=False)
    app_base_url: str = "http://localhost:8080"
    app_timezone: str = "America/Bahia"
    database_url: str = Field(repr=False)

    tiktok_client_key: str = ""
    tiktok_client_secret: str = Field(default="", repr=False)
    tiktok_redirect_uri: str = ""
    tiktok_access_token_encryption_key: str = Field(repr=False)
    tiktok_direct_post_enabled: bool = False
    tiktok_draft_upload_enabled: bool = False
    tiktok_app_audited: bool = False
    tiktok_extra_scopes: str = ""
    tiktok_transfer_method: Literal["auto", "PULL_FROM_URL", "FILE_UPLOAD"] = "auto"
    tiktok_verified_url_prefix: str = ""
    tiktok_api_base_url: str = "https://open.tiktokapis.com"
    tiktok_api_version: str = "v2"
    tiktok_authorize_url: str = "https://www.tiktok.com/v2/auth/authorize/"

    storage_type: Literal["local", "s3"] = "local"
    storage_path: Path = Path("./storage")
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_access_key: str = Field(default="", repr=False)
    s3_secret_key: str = Field(default="", repr=False)
    s3_region: str = ""

    scheduler_interval_seconds: int = Field(default=30, ge=5)
    scheduler_max_delay_minutes: int = Field(default=1440, ge=5)
    upload_max_size_mb: int = Field(default=4096, ge=1)
    session_hours: int = 24 * 7
    log_level: str = "INFO"

    # Requisitos de mídia do TikTok, conferidos em 26/12/2026 (docs/TIKTOK_INTEGRATION.md).
    # Configuráveis para acompanhar a documentação sem mudar código.
    video_containers: str = "mp4,mov,webm"
    video_codecs: str = "h264,hevc,vp8,vp9"
    video_min_fps: float = 23
    video_max_fps: float = 60
    video_min_dimension: int = 360
    video_max_dimension: int = 4096
    video_max_duration_seconds: int = 600
    video_max_size_mb: int = 4096

    @field_validator("app_timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        ZoneInfo(v)
        return v

    @field_validator("tiktok_access_token_encryption_key")
    @classmethod
    def _fernet(cls, v: str) -> str:
        try:
            Fernet(v.encode())
        except ValueError as exc:
            raise ValueError("chave inválida; use scripts/generate_secrets.py") from exc
        return v

    @model_validator(mode="after")
    def _coerencia(self):
        self.app_base_url = self.app_base_url.rstrip("/")
        prefix = self.tiktok_verified_url_prefix
        if prefix and not (prefix.startswith("https://") and prefix.endswith("/media/")):
            raise ValueError("TIKTOK_VERIFIED_URL_PREFIX deve ser https://SEU_DOMINIO/media/")
        if self.tiktok_transfer_method == "PULL_FROM_URL" and not prefix:
            raise ValueError("PULL_FROM_URL exige TIKTOK_VERIFIED_URL_PREFIX")
        if self.storage_type == "s3" and not self.s3_bucket:
            raise ValueError("STORAGE_TYPE=s3 exige S3_BUCKET")
        if self.is_production and not self.app_base_url.startswith("https://"):
            raise ValueError("Em produção APP_BASE_URL deve usar https://")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def secure_cookies(self) -> bool:
        return self.app_base_url.startswith("https://")

    @property
    def base_host(self) -> str:
        return urlparse(self.app_base_url).hostname or "localhost"

    @property
    def oauth_configured(self) -> bool:
        return bool(self.tiktok_client_key and self.tiktok_client_secret and self.tiktok_redirect_uri)

    @property
    def transfer_method(self) -> str:
        if self.tiktok_transfer_method != "auto":
            return self.tiktok_transfer_method
        return "PULL_FROM_URL" if self.tiktok_verified_url_prefix else "FILE_UPLOAD"

    @property
    def requested_scopes(self) -> list[str]:
        scopes = ["user.info.basic"]
        if self.tiktok_direct_post_enabled:
            scopes.append("video.publish")
        if self.tiktok_draft_upload_enabled:
            scopes.append("video.upload")
        scopes += [s.strip() for s in self.tiktok_extra_scopes.split(",") if s.strip()]
        return list(dict.fromkeys(scopes))


@lru_cache
def get_settings() -> Settings:
    return Settings()
