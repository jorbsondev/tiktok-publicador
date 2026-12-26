"""POST /v2/post/publish/status/fetch/"""
from dataclasses import dataclass, field

from app.integrations.tiktok.client import TikTokClient

PROCESSING_UPLOAD = "PROCESSING_UPLOAD"
PROCESSING_DOWNLOAD = "PROCESSING_DOWNLOAD"
SEND_TO_USER_INBOX = "SEND_TO_USER_INBOX"
PUBLISH_COMPLETE = "PUBLISH_COMPLETE"
FAILED = "FAILED"

# Falhas em que a própria documentação orienta tentar de novo.
RETRYABLE_REASONS = {"internal", "video_pull_failed"}


@dataclass
class PublishStatus:
    status: str
    fail_reason: str = ""
    uploaded_bytes: int | None = None
    post_ids: list[str] = field(default_factory=list)


def fetch(client: TikTokClient, token: str, publish_id: str) -> PublishStatus:
    d = client.api("POST", "post/publish/status/fetch/", token, json={"publish_id": publish_id})
    return PublishStatus(
        status=d.get("status", ""), fail_reason=d.get("fail_reason", ""), uploaded_bytes=d.get("uploaded_bytes"),
        # "publicaly" é a grafia da própria API.
        post_ids=[str(i) for i in d.get("publicaly_available_post_id") or []],
    )
