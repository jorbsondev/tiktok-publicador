"""Metadados por FFprobe e requisitos de mídia do TikTok (limites em app/config.py)."""
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.config import get_settings
from app.services.errors import DomainError

MIME = {"mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm"}


@dataclass
class VideoInfo:
    container: str
    codec: str
    width: int
    height: int
    duration: float
    fps: float

    @property
    def mime_type(self) -> str:
        return MIME[self.container]


def _run(args: list[str], timeout: int) -> bytes:
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout, check=True, stdin=subprocess.DEVNULL).stdout
    except FileNotFoundError as exc:
        raise RuntimeError(f"{args[0]} não está instalado no servidor.") from exc
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise DomainError("O arquivo não pôde ser lido como vídeo.") from exc


def _container(fmt: dict) -> str | None:
    names = fmt.get("format_name", "").split(",")
    if "webm" in names:
        return "webm"
    if "mp4" in names:
        return "mov" if fmt.get("tags", {}).get("major_brand", "").strip() == "qt" else "mp4"
    return None


def _ratio(value: str | None) -> float:
    num, _, den = (value or "0").partition("/")
    return float(num) / float(den or 1) if float(den or 1) else 0.0


def probe(path: Path) -> VideoInfo:
    data = json.loads(_run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-print_format", "json",
        "-show_format", "-show_streams", str(path)], 60))
    fmt = data.get("format", {})
    container = _container(fmt)
    stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"
                   and not s.get("disposition", {}).get("attached_pic")), None)
    if container is None or stream is None:
        raise DomainError("Formato não aceito. Envie um vídeo MP4, MOV ou WebM.")
    duration = float(stream.get("duration") or fmt.get("duration") or 0)
    if duration <= 0:
        raise DomainError("Não foi possível identificar a duração do vídeo.")
    width, height = int(stream["width"]), int(stream["height"])
    rotation = next((abs(int(d["rotation"])) for d in stream.get("side_data_list", []) if "rotation" in d), 0)
    if rotation % 180 == 90:
        width, height = height, width
    fps = _ratio(stream.get("avg_frame_rate")) or _ratio(stream.get("r_frame_rate"))
    return VideoInfo(container, stream.get("codec_name", "?"), width, height, duration, round(fps, 3))


def tiktok_issues(info: VideoInfo, size: int) -> list[str]:
    """Motivos pelos quais a API recusaria o vídeo. O modo manual continua permitido."""
    s, issues = get_settings(), []
    if info.container not in s.video_containers.split(","):
        issues.append(f"Formato {info.container.upper()} não aceito.")
    if info.codec not in s.video_codecs.split(","):
        issues.append(f"Codec {info.codec} não aceito. Recomendado: H.264.")
    # Tolerância para taxas fracionárias como 23,976 e 59,94 arredondadas.
    if not s.video_min_fps - 0.05 <= info.fps <= s.video_max_fps + 0.05:
        issues.append(f"{info.fps:g} quadros por segundo; o aceito é de {s.video_min_fps:g} a {s.video_max_fps:g}.")
    if min(info.width, info.height) < s.video_min_dimension or max(info.width, info.height) > s.video_max_dimension:
        issues.append(f"Resolução {info.width}×{info.height}; cada lado deve ter de "
                      f"{s.video_min_dimension} a {s.video_max_dimension} pixels.")
    if info.duration > s.video_max_duration_seconds:
        issues.append(f"Duração acima de {s.video_max_duration_seconds // 60} minutos.")
    if size > s.video_max_size_mb * 1024**2:
        issues.append(f"Arquivo acima de {s.video_max_size_mb} MB.")
    return issues


def make_thumbnail(source: Path, target: Path, duration: float) -> bool:
    try:
        _run(["ffmpeg", "-y", "-v", "error", "-protocol_whitelist", "file", "-ss", str(min(1.0, duration / 2)),
              "-i", str(source), "-frames:v", "1", "-vf", "scale=360:-2", str(target)], 60)
    except DomainError:
        return False
    return target.is_file()
