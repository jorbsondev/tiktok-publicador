"""Transferência do arquivo: PULL_FROM_URL ou FILE_UPLOAD em partes."""
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from app.integrations.tiktok.client import TikTokClient
from app.integrations.tiktok.exceptions import TikTokAPIError, TikTokTransportError, UploadURLExpired

MIB = 1024 * 1024
CHUNK = 10 * MIB          # permitido: 5 MB a 64 MB
SINGLE_CHUNK_MAX = 64 * MIB
MAX_CHUNKS = 1000
RETRIES = 4


@dataclass
class PublishInit:
    publish_id: str
    upload_url: str | None = None

    @classmethod
    def parse(cls, data: dict) -> "PublishInit":
        if not data.get("publish_id"):
            raise TikTokTransportError("O TikTok não devolveu o publish_id.", sent=True)
        return cls(data["publish_id"], data.get("upload_url"))


def plan_chunks(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count). O último bloco absorve o resto da divisão."""
    if size <= SINGLE_CHUNK_MAX:
        return size, 1
    chunk = max(CHUNK, -(-size // MAX_CHUNKS))
    return chunk, size // chunk


def file_source(size: int) -> dict:
    chunk, count = plan_chunks(size)
    return {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}


def url_source(url: str) -> dict:
    return {"source": "PULL_FROM_URL", "video_url": url}


Reader = Callable[[int, int], Iterator[bytes]]


def upload_file(client: TikTokClient, upload_url: str, size: int, mime: str, read: Reader,
                on_progress: Callable[[], None] = lambda: None, sleep: Callable[[float], None] = time.sleep) -> None:
    """Envia em ordem. Reenviar um bloco é seguro: a faixa de bytes identifica a parte."""
    chunk, count = plan_chunks(size)
    for index in range(count):
        start = index * chunk
        end = size if index == count - 1 else start + chunk
        for attempt in range(RETRIES):
            on_progress()
            try:
                response = client.send("PUT", upload_url, content=read(start, end - start), headers={
                    "Content-Type": mime, "Content-Length": str(end - start),
                    "Content-Range": f"bytes {start}-{end - 1}/{size}"})
                status = response.status_code
            except TikTokTransportError:
                status = 0
            if status in (200, 201, 206):
                break
            if status == 403:
                raise UploadURLExpired("O endereço de envio expirou.")
            if status == 416 and attempt:
                # A tentativa anterior chegou, mas a resposta se perdeu.
                break
            if 400 <= status < 500:
                raise TikTokAPIError("upload_rejected", f"HTTP {status} no envio do arquivo", status)
            sleep(2 ** attempt)
        else:
            raise TikTokTransportError("O envio do arquivo foi interrompido.", sent=True)
