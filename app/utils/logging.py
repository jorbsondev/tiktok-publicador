"""Logs estruturados em JSON, sem credenciais."""
import json
import logging
import re
import sys
from datetime import datetime, timezone

_SECRET = re.compile(
    r"(?i)(bearer\s+|(?:access_token|refresh_token|client_secret|upload_token|password|\bcode)[\"']?\s*[=:]\s*[\"']?)"
    r"[^\s\"'&,}]+"
)
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


def redact(text: str) -> str:
    return _SECRET.sub(r"\1[oculto]", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname, "logger": record.name, "message": record.getMessage(),
        }
        data.update({k: v for k, v in vars(record).items() if k not in _STANDARD})
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        # Antes de serializar: depois, a troca poderia quebrar as aspas do JSON.
        clean = {k: v if isinstance(v, (int, float, bool, type(None))) else redact(str(v)) for k, v in data.items()}
        return json.dumps(clean, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # Em INFO o httpx registra URLs, e a upload_url do TikTok contém um token.
    for noisy in ("httpx", "httpcore", "apscheduler", "botocore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
