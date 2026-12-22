"""Local demuxing only: restrict formats/protocols, then transcribe normalized audio."""

import hashlib
import json
import shutil
from pathlib import Path

from .core import US, ForgeError
from .process import run

FORMATS = "mov,matroska,webm,avi,wav,mp3,flac,ogg,mpeg,mpegts"


def input_args(path: Path) -> list[str]:
    return ["-protocol_whitelist", "file", "-format_whitelist", FORMATS, "-i", str(path)]


def probe(path: Path, **kwargs) -> dict:
    raw = run(
        [
            "ffprobe",
            "-v",
            "error",
            *input_args(path),
            "-show_format",
            "-show_streams",
            "-of",
            "json",
        ],
        timeout=30,
        **kwargs,
    )
    try:
        data = json.loads(raw)
        duration = float(data["format"]["duration"])
        video = next(s for s in data["streams"] if s["codec_type"] == "video")
        audio = next(s for s in data["streams"] if s["codec_type"] == "audio")
        if not 0 < duration < 86400 or not 0 < video["width"] * video["height"] <= 3840 * 2160:
            raise ValueError()
        if video.get("codec_name") not in {
            "h264",
            "hevc",
            "vp8",
            "vp9",
            "av1",
            "mpeg4",
            "mpeg2video",
            "ffv1",
        }:
            raise ValueError()
        return {
            "duration": round(duration * US),
            "video": video,
            "audio": audio,
            "format": data["format"],
        }
    except (KeyError, StopIteration, TypeError, ValueError) as exc:
        raise ForgeError(
            "Require supported video and audio streams with bounded duration/resolution"
        ) from exc


def ingest(
    source: str,
    directory: Path,
    max_bytes: int,
    max_duration: float,
    allow_remote: bool = False,
    cache_dir: Path | None = None,
    **kwargs,
) -> tuple[Path, str, dict]:
    if "://" in source:
        if not allow_remote:
            raise ForgeError(
                "Remote ingestion disabled: pass --allow-remote for authorized YouTube URLs or export media locally; see SECURITY.md"
            )
        from .ingest_remote import ingest_youtube

        return ingest_youtube(
            source,
            directory,
            max_bytes,
            max_duration,
            cache_dir=cache_dir,
            **kwargs,
        )
    original = Path(source).expanduser().resolve(strict=True)
    if not original.is_file() or original.stat().st_size > max_bytes:
        raise ForgeError("Source is not a regular file or exceeds size limit")
    if shutil.disk_usage(directory).free < max(original.stat().st_size * 3, 512 * 1024**2):
        raise ForgeError("Insufficient free storage")
    meta = probe(original, **kwargs)
    if meta["duration"] > max_duration * US:
        raise ForgeError("Source exceeds duration limit")
    destination = directory / "source.media"
    digest = hashlib.sha256()
    size = 0
    with original.open("rb") as src, destination.open("xb") as dst:
        while block := src.read(1024**2):
            size += len(block)
            if size > max_bytes:
                raise ForgeError("Source grew beyond size limit")
            if kwargs.get("cancelled", lambda: False)():
                from .core import Cancelled

                raise Cancelled("Job cancelled")
            digest.update(block)
            dst.write(block)
    # Probe persistent bytes again to detect changes during ingestion.
    meta = probe(destination, **kwargs)
    if meta["duration"] > max_duration * US:
        raise ForgeError("Copied source exceeds duration limit")
    return destination, digest.hexdigest(), meta


def encoder_works(encoder: str) -> bool:
    try:
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=s=1080x1920:r=30",
                "-frames:v",
                "3",
                "-c:v",
                encoder,
                "-pix_fmt",
                "yuv420p",
                "-f",
                "null",
                "-",
            ],
            timeout=20,
        )
        return True
    except ForgeError:
        return False
