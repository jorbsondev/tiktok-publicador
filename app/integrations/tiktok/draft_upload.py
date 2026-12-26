"""POST /v2/post/publish/inbox/video/init/ (escopo video.upload)

O endpoint aceita apenas source_info: a legenda não pode ser enviada junto com o rascunho.
"""
from app.integrations.tiktok.client import TikTokClient
from app.integrations.tiktok.transfer import PublishInit


def init(client: TikTokClient, token: str, source: dict) -> PublishInit:
    return PublishInit.parse(client.api("POST", "post/publish/inbox/video/init/", token,
                                        json={"source_info": source}))
