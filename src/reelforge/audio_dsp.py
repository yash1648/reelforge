"""EBU R128 loudness measurement, normalization, compression, denoise, and fade DSP."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .core import ForgeError
from .creative import AudioTreatment
from .media import input_args


@dataclass(frozen=True)
class LoudnessReport:
    integrated_lufs: float
    true_peak_dbtp: float
    lra_lu: float
    target_lufs: float | None = None
    compliant: bool = False


def measure_loudness(
    media_path: Path, *, target_lufs: float = -14.0, max_true_peak: float = -0.5
) -> LoudnessReport:
    """Measure actual EBU R128 integrated loudness, true peak, and LRA via FFmpeg loudnorm."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        *input_args(media_path),
        "-vn",
        "-af",
        f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise ForgeError("Loudness measurement failed")
    match = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", proc.stderr)
    if not match:
        raise ForgeError("Unable to parse loudnorm measurement output")
    data = json.loads(match.group(0))
    try:
        lufs = float(data["input_i"])
        tp = float(data["input_tp"])
        lra = float(data["input_lra"])
    except (KeyError, ValueError, TypeError) as exc:
        raise ForgeError("Malformed loudnorm measurement fields") from exc
    # Explicit post-encoding tolerance accounts for AAC inter-sample overshoot (~0.2-0.5 dB).
    compliant = abs(lufs - target_lufs) <= 2.0 and tp <= max_true_peak
    return LoudnessReport(
        integrated_lufs=round(lufs, 2),
        true_peak_dbtp=round(tp, 2),
        lra_lu=round(lra, 2),
        target_lufs=target_lufs,
        compliant=compliant,
    )


def build_audio_filter(treatment: AudioTreatment, duration_s: float) -> str:
    """Build deterministic short-form audio DSP filterchain (speech-preserving)."""
    treatment.validate()
    stages: list[str] = ["aresample=async=1:first_pts=0"]
    if treatment.highpass_hz > 0:
        stages.append(f"highpass=f={treatment.highpass_hz}")
    if treatment.denoise:
        stages.append("afftdn=nf=-25")
    if treatment.compress:
        stages.append("acompressor=threshold=-20dB:ratio=3:attack=10:release=120")
    # Apply 0.5 dB headroom so lossy post-encode AAC stays safely <= target true peak.
    tp_pre = max(-6.0, treatment.true_peak_dbtp - 0.5)
    stages.append(f"loudnorm=I={treatment.target_lufs:.1f}:TP={tp_pre:.1f}:LRA=11")
    if treatment.fade_in_ms > 0:
        stages.append(f"afade=t=in:st=0:d={treatment.fade_in_ms / 1000.0:.3f}")
    if treatment.fade_out_ms > 0 and duration_s > treatment.fade_out_ms / 1000.0 + 0.1:
        st = max(0.0, duration_s - treatment.fade_out_ms / 1000.0)
        stages.append(f"afade=t=out:st={st:.3f}:d={treatment.fade_out_ms / 1000.0:.3f}")
    return ",".join(stages)
