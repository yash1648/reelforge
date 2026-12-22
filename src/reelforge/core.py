"""Validated, versioned IR. All edit times use integer microseconds."""

import json
import math
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

US = 1_000_000
FPS = 30


class ForgeError(Exception):
    pass


class Cancelled(ForgeError):
    pass


def ticks(seconds: float) -> int:
    if not math.isfinite(seconds) or seconds < 0:
        raise ForgeError("Non-finite or negative timestamp")
    return round(seconds * US)


def frame_time(value: int, up: bool = False) -> int:
    frame = (value * FPS + (US - 1 if up else 0)) // US
    return round(frame * US / FPS)


@dataclass
class Word:
    start: int
    end: int
    text: str


@dataclass
class Segment:
    start: int
    end: int
    text: str
    words: list[Word] = field(default_factory=list)


@dataclass
class Transcript:
    segments: list[Segment]
    language: str = "unknown"
    engine: str = "imported"
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, data: dict[str, Any], duration: int) -> "Transcript":
        try:
            segments = []
            previous = 0
            warnings = list(data.get("warnings", []))
            for raw in data["segments"]:
                start, end = raw["start"], raw["end"]
                if type(start) is not int or type(end) is not int:
                    raise ForgeError("Timestamps must be integer microseconds")
                if not 0 <= previous <= start < end <= duration:
                    raise ForgeError("Invalid or overlapping segment timestamps")
                text = str(raw["text"]).strip()
                if not text or len(text) > 10000:
                    raise ForgeError("Empty or oversized segment text")
                words: list[Word] = []
                last = start
                for w in raw.get("words", []):
                    if (
                        type(w["start"]) is not int
                        or type(w["end"]) is not int
                        or not last <= w["start"] < w["end"] <= end
                        or not str(w["text"]).strip()
                    ):
                        words = []
                        warnings.append("Unreliable word alignment; segment captions used")
                        break
                    words.append(Word(w["start"], w["end"], str(w["text"]).strip()))
                    last = w["end"]
                segments.append(Segment(start, end, text, words))
                previous = end
            return cls(
                segments,
                str(data.get("language", "unknown")),
                str(data.get("engine", "imported")),
                warnings,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ForgeError("Malformed transcript") from exc


@dataclass
class Clip:
    start: int
    end: int
    score: float
    reasons: list[str]
    text: str


SUPPORTED_FRAMINGS = frozenset(
    {
        "fit",
        "center",
        "smart",
        "face",
        "dynamic_crop",
        "split_vertical",
        "pip",
        "group",
        "content_focus",
    }
)
SUPPORTED_CAPTION_PRESETS = frozenset(
    {
        "bold_kinetic",
        "clean_minimal",
        "podcast_highlight",
        "cinematic_minimal",
        "educational_highlight",
        "documentary_clean",
        "creator_punch",
        "tech_neon",
    }
)


@dataclass
class Timeline:
    source_sha256: str
    source_duration: int
    clips: list[Clip]
    framing: str = "fit"
    caption_preset: str = "clean_minimal"
    version: int = 1
    width: int = 1080
    height: int = 1920
    fps: int = FPS

    def validate(self) -> None:
        if (
            self.version != 1
            or (self.width, self.height, self.fps) != (1080, 1920, 30)
            or self.framing not in SUPPORTED_FRAMINGS
            or self.caption_preset not in SUPPORTED_CAPTION_PRESETS
        ):
            raise ForgeError("Unsupported timeline configuration")
        if len(self.source_sha256) != 64:
            raise ForgeError("Invalid source identity")
        for clip in self.clips:
            if (
                type(clip.start) is not int
                or type(clip.end) is not int
                or not 0 <= clip.start < clip.end <= self.source_duration
                or not math.isfinite(clip.score)
            ):
                raise ForgeError("Invalid clip bounds or score")
            for time in (clip.start, clip.end):
                if abs(time - round(round(time * FPS / US) * US / FPS)) > 1:
                    raise ForgeError("Clip boundary is not frame aligned")


def write_json(path: Path, value: Any) -> None:
    # Unique temporary name: concurrent writers must never collide on the
    # staging file or delete each other's in-flight rename.
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def dump(value: Any) -> dict[str, Any]:
    return asdict(value)
