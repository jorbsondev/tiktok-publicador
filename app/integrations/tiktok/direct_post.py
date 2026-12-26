"""POST /v2/post/publish/video/init/ (escopo video.publish)"""
from dataclasses import asdict, dataclass

from app.integrations.tiktok.client import TikTokClient
from app.integrations.tiktok.transfer import PublishInit


@dataclass
class PostInfo:
    title: str
    privacy_level: str
    disable_comment: bool
    disable_duet: bool
    disable_stitch: bool
    brand_content_toggle: bool
    brand_organic_toggle: bool
    is_aigc: bool


def init(client: TikTokClient, token: str, info: PostInfo, source: dict) -> PublishInit:
    return PublishInit.parse(client.api("POST", "post/publish/video/init/", token,
                                        json={"post_info": asdict(info), "source_info": source}))
