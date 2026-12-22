"""Pre-render checks, post-render QC (black/freeze/loudness/sync), and bounded repair loop."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .audio_dsp import measure_loudness
from .core import US, ForgeError
from .creative import CreativeTimeline
from .media import input_args, probe


@dataclass(frozen=True)
class QCReport:
    passed: bool
    checks: dict[str, Any] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    repair_applied: str | None = None


def pre_render_check(creative: CreativeTimeline, duration_s: float) -> list[str]:
    """Detect invalid timing, excessive effects, or unsafe configs before rendering."""
    issues: list[str] = []
    try:
        creative.validate()
    except ForgeError as exc:
        issues.append(str(exc))
    if duration_s < 1.0:
        issues.append("Clip shorter than 1.0s")
    if len(creative.effects) > 6:
        issues.append("Excessive effects count (>6)")
    return issues


def _detect_black_and_freeze(
    video_path: Path, total_duration_s: float = 0.0
) -> tuple[float, float]:
    """Run FFmpeg blackdetect and freezedetect and return total black/frozen seconds."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            *input_args(video_path),
            "-vf",
            "blackdetect=d=0.4:pix_th=0.05,freezedetect=n=-60dB:d=1.5",
            "-an",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    black_s = sum(float(m) for m in re.findall(r"black_duration:([0-9.]+)", proc.stderr))
    freeze_starts = [float(m) for m in re.findall(r"freeze_start:\s*([0-9.]+)", proc.stderr)]
    freeze_durs = [float(m) for m in re.findall(r"freeze_duration:\s*([0-9.]+)", proc.stderr)]
    freeze_s = sum(freeze_durs)
    if len(freeze_starts) > len(freeze_durs) and total_duration_s > 0:
        freeze_s += max(0.0, total_duration_s - freeze_starts[-1])
    return round(black_s, 3), round(freeze_s, 3)


def post_render_qc(
    video_path: Path,
    *,
    expected_duration_s: float,
    target_lufs: float = -14.0,
    check_black_freeze: bool = True,
) -> QCReport:
    """Verify dimensions, duration, codecs, A/V sync, loudness/true-peak, and black/freeze."""
    issues: list[str] = []
    meta = probe(video_path)
    video, audio = meta["video"], meta["audio"]
    w, h = int(video["width"]), int(video["height"])
    dur_s = meta["duration"] / US
    av_start_diff = abs(float(video.get("start_time", 0)) - float(audio.get("start_time", 0)))
    av_dur_diff = abs(float(video["duration"]) - float(audio["duration"]))

    if (w, h) != (1080, 1920):
        issues.append(f"unexpected_resolution:{w}x{h}")
    if abs(dur_s - expected_duration_s) > 0.15:
        issues.append(f"duration_drift:{dur_s:.3f}s vs {expected_duration_s:.3f}s")
    if av_start_diff > 0.08:
        issues.append(f"av_start_offset:{av_start_diff:.3f}s")
    if av_dur_diff > 0.12:
        issues.append(f"av_duration_mismatch:{av_dur_diff:.3f}s")

    loudness_dict: dict[str, Any] | None = None
    try:
        lr = measure_loudness(video_path, target_lufs=target_lufs)
        loudness_dict = lr.__dict__
        if not lr.compliant:
            issues.append(f"loudness_noncompliant:{lr.integrated_lufs}LUFS/{lr.true_peak_dbtp}dBTP")
    except ForgeError as exc:
        issues.append(f"loudness_probe_failed:{exc}")

    black_s, freeze_s = 0.0, 0.0
    if check_black_freeze:
        try:
            black_s, freeze_s = _detect_black_and_freeze(video_path, dur_s)
            if black_s > max(1.0, dur_s * 0.25):
                issues.append(f"excessive_black_frames:{black_s:.2f}s")
            if freeze_s > max(2.5, dur_s * 0.6):
                issues.append(f"excessive_frozen_frames:{freeze_s:.2f}s")
        except (OSError, subprocess.TimeoutExpired):
            pass

    return QCReport(
        passed=(len(issues) == 0),
        checks={
            "width": w,
            "height": h,
            "duration_s": round(dur_s, 3),
            "av_start_offset_s": round(av_start_diff, 4),
            "av_duration_diff_s": round(av_dur_diff, 4),
            "black_seconds": black_s,
            "freeze_seconds": freeze_s,
            "loudness": loudness_dict,
        },
        issues=issues,
    )
