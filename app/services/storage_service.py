"""Armazenamento abstrato: disco local ou S3 compatível."""
import os
import shutil
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import Settings, get_settings

BLOCK = 1024 * 1024


class StorageError(RuntimeError):
    pass


@dataclass
class StorageHealth:
    ok: bool
    detail: str


class Storage(ABC):
    @property
    @abstractmethod
    def temp_dir(self) -> Path: ...

    @abstractmethod
    def put_file(self, source: Path, key: str) -> None:
        """Move o arquivo temporário para o armazenamento definitivo."""

    @abstractmethod
    def size(self, key: str) -> int | None:
        """Tamanho em bytes, ou None se não existir."""

    @abstractmethod
    def read(self, key: str, start: int = 0, length: int | None = None) -> Iterator[bytes]: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def health(self) -> StorageHealth: ...


class LocalStorage(Storage):
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        (self.root / "tmp").mkdir(parents=True, exist_ok=True)

    @property
    def temp_dir(self) -> Path:
        return self.root / "tmp"

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise StorageError("Caminho fora do armazenamento.")
        return path

    def put_file(self, source: Path, key: str) -> None:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)

    def size(self, key: str) -> int | None:
        path = self._path(key)
        return path.stat().st_size if path.is_file() else None

    def read(self, key: str, start: int = 0, length: int | None = None) -> Iterator[bytes]:
        with self._path(key).open("rb") as f:
            f.seek(start)
            left = length
            while left is None or left > 0:
                block = f.read(BLOCK if left is None else min(BLOCK, left))
                if not block:
                    break
                if left is not None:
                    left -= len(block)
                yield block

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def health(self) -> StorageHealth:
        try:
            with tempfile.TemporaryFile(dir=self.temp_dir):
                pass
            free = shutil.disk_usage(self.root).free / 1024**3
        except OSError as exc:
            return StorageHealth(False, f"Disco local sem escrita: {exc.strerror}")
        return StorageHealth(free > 1, f"Disco local, {free:.1f} GB livres")


class S3Storage(Storage):
    def __init__(self, s: Settings) -> None:
        self.bucket = s.s3_bucket
        self._tmp = Path(tempfile.gettempdir()) / "tiktok-publisher"
        self._tmp.mkdir(parents=True, exist_ok=True)
        self.client = boto3.client(
            "s3", endpoint_url=s.s3_endpoint or None, region_name=s.s3_region or None,
            aws_access_key_id=s.s3_access_key or None, aws_secret_access_key=s.s3_secret_key or None,
            config=Config(connect_timeout=10, read_timeout=60, retries={"max_attempts": 3}),
        )

    @property
    def temp_dir(self) -> Path:
        return self._tmp

    @contextmanager
    def _errors(self):
        try:
            yield
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(f"Falha no armazenamento S3: {type(exc).__name__}") from exc

    def put_file(self, source: Path, key: str) -> None:
        with self._errors():
            self.client.upload_file(str(source), self.bucket, key)
        source.unlink(missing_ok=True)

    def size(self, key: str) -> int | None:
        with self._errors():
            try:
                return self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
            except ClientError as exc:
                if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                    return None
                raise

    def read(self, key: str, start: int = 0, length: int | None = None) -> Iterator[bytes]:
        extra = {}
        if start or length is not None:
            extra["Range"] = f"bytes={start}-" + ("" if length is None else str(start + length - 1))
        with self._errors():
            body = self.client.get_object(Bucket=self.bucket, Key=key, **extra)["Body"]
            try:
                yield from body.iter_chunks(BLOCK)
            finally:
                body.close()

    def delete(self, key: str) -> None:
        with self._errors():
            self.client.delete_object(Bucket=self.bucket, Key=key)

    def health(self) -> StorageHealth:
        try:
            with self._errors():
                self.client.head_bucket(Bucket=self.bucket)
        except StorageError as exc:
            return StorageHealth(False, str(exc))
        return StorageHealth(True, f"S3, bucket {self.bucket}")


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    return S3Storage(s) if s.storage_type == "s3" else LocalStorage(s.storage_path)
