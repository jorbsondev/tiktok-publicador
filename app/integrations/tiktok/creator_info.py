"""POST /v2/post/publish/creator_info/query/"""
from dataclasses import dataclass, field

from app.integrations.tiktok.client import TikTokClient


@dataclass
class CreatorInfo:
    """Campos ausentes ficam None; interação sem informação é tratada como indisponível."""
    username: str | None = None
    nickname: str | None = None
    avatar_url: str | None = None
    privacy_level_options: list[str] = field(default_factory=list)
    comment_disabled: bool = True
    duet_disabled: bool = True
    stitch_disabled: bool = True
    max_video_post_duration_sec: int | None = None


def query(client: TikTokClient, token: str) -> CreatorInfo:
    d = client.api("POST", "post/publish/creator_info/query/", token)
    return CreatorInfo(
        username=d.get("creator_username"), nickname=d.get("creator_nickname"), avatar_url=d.get("creator_avatar_url"),
        privacy_level_options=list(d.get("privacy_level_options") or []),
        comment_disabled=d.get("comment_disabled", True), duet_disabled=d.get("duet_disabled", True),
        stitch_disabled=d.get("stitch_disabled", True),
        max_video_post_duration_sec=d.get("max_video_post_duration_sec"),
    )
