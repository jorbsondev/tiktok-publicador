import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings

_hasher = PasswordHasher()
# Verificado quando o usuário não existe, para o tempo de resposta não revelar isso.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        ok = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return ok and password_hash is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def same(a: str | None, b: str | None) -> bool:
    return bool(a and b) and hmac.compare_digest(a.encode(), b.encode())


class TokenDecryptError(RuntimeError):
    pass


def encrypt(value: str) -> str:
    return Fernet(get_settings().tiktok_access_token_encryption_key.encode()).encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return Fernet(get_settings().tiktok_access_token_encryption_key.encode()).decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise TokenDecryptError("Token não pôde ser lido: a chave de criptografia mudou.") from exc


def sign_media(video_id: str, expires: int) -> str:
    key = get_settings().app_secret_key.encode()
    return hmac.new(key, f"media:{video_id}:{expires}".encode(), hashlib.sha256).hexdigest()


def media_signature_valid(video_id: str, expires: int, signature: str) -> bool:
    return expires >= time.time() and same(sign_media(video_id, expires), signature)


def webhook_signature_valid(header: str, body: bytes, client_secret: str, tolerance: int = 300) -> bool:
    """TikTok-Signature: t=<timestamp>,s=<HMAC-SHA256 hex de "t.corpo">."""
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    stamp, signature = parts.get("t", ""), parts.get("s", "")
    if not client_secret or not stamp.isdigit() or abs(time.time() - int(stamp)) > tolerance:
        return False
    expected = hmac.new(client_secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return same(expected, signature)


class RateLimiter:
    """Janela deslizante em memória. Vale por processo: o serviço web roda com um processo."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:
                self._hits.clear()
            hits = self._hits[key]
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
