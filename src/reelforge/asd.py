"""Active-speaker detection interface, smoothed state machine, and diarization feasibility."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .core import ForgeError

ASD_MODEL_REGISTRY: dict[str, dict[str, Any]] = {
    "talknet": {
        "repo": "TaoRuijie/TalkNet-ASD",
        "license": "MIT (code); pretrained weights terms require review before redistribution",
        "input": "synchronized 112x112 grayscale face crops (25fps) + 13-dim MFCC audio (100fps)",
        "approx_size_mb": 65,
        "status": "requires_local_weights_and_torch",
    },
    "lr-asd": {
        "repo": "Junhua-Liao/LR-ASD",
        "license": "MIT (code); pretrained weights terms require review before redistribution",
        "input": "synchronized face crops + MFCC audio",
        "approx_size_mb": 40,
        "status": "requires_local_weights_and_onnx_or_torch",
    },
}

DIARIZATION_FEASIBILITY: dict[str, Any] = {
    "pyannote-audio": {
        "license": "MIT (library); speaker-diarization-3.1 weights are gated on Hugging Face",
        "vram_estimate_mib": 1200,
        "feasibility_4gb_gpu": "feasible sequentially (after ASR unload), gated token required",
        "status": "optional_deferred",
    },
    "sherpa-onnx": {
        "license": "Apache-2.0",
        "vram_estimate_mib": 0,
        "feasibility_4gb_gpu": "CPU-friendly ONNX segmentation + embedding clustering",
        "status": "recommended_local_candidate",
    },
}

ASD_STATES = frozenset({"speaking", "not_speaking", "uncertain", "off_screen", "overlapping"})


@dataclass(frozen=True)
class SpeakerTimelineSample:
    time_s: float
    track_id: int | None
    confidence: float  # [0, 1]
    state: str  # One of ASD_STATES


@dataclass(frozen=True)
class ActiveSpeakerResult:
    backend: str
    verified_speaker_identity: bool
    samples: list[SpeakerTimelineSample] = field(default_factory=list)
    dominant_track_id: int | None = None
    off_screen_ratio: float = 0.0
    overlap_ratio: float = 0.0
    uncertain_ratio: float = 1.0
    note: str = ""


def smooth_speaker_timeline(
    raw_scores_by_time: list[tuple[float, dict[int, float], float]],
    *,
    ema_alpha: float = 0.35,
    speak_thresh: float = 0.58,
    silence_thresh: float = 0.25,
    min_hold_samples: int = 3,
    audio_active_rms: float = 0.015,
) -> ActiveSpeakerResult:
    """Smooth per-track speaking confidence with EMA and hysteresis; handle off-screen/overlap."""
    if not raw_scores_by_time:
        return ActiveSpeakerResult(
            backend="proxy_lip_rms",
            verified_speaker_identity=False,
            note="No synchronized samples; cannot assess active speaker.",
        )

    ema: dict[int, float] = {}
    samples: list[SpeakerTimelineSample] = []
    cur_dominant: int | None = None
    challenger: int | None = None
    challenger_streak = 0
    track_counts: dict[int, int] = {}
    off_screen = 0
    overlap = 0
    uncertain = 0

    for t_s, track_scores, rms in raw_scores_by_time:
        audio_active = rms >= audio_active_rms
        # Update EMA for observed tracks
        for tid, raw in track_scores.items():
            prev = ema.get(tid, raw)
            ema[tid] = ema_alpha * max(0.0, min(1.0, raw)) + (1.0 - ema_alpha) * prev
        # Decay missing tracks
        for tid in list(ema.keys()):
            if tid not in track_scores:
                ema[tid] *= 0.6
                if ema[tid] < 0.05:
                    ema.pop(tid, None)

        if not track_scores:
            state = "off_screen" if audio_active else "not_speaking"
            if state == "off_screen":
                off_screen += 1
            samples.append(SpeakerTimelineSample(round(t_s, 3), None, 0.0, state))
            continue

        if not audio_active:
            samples.append(SpeakerTimelineSample(round(t_s, 3), None, 0.0, "not_speaking"))
            continue

        active = {tid: ema[tid] for tid in track_scores}
        high = [tid for tid, sc in active.items() if sc >= speak_thresh]
        ranked = sorted(active.items(), key=lambda kv: kv[1], reverse=True)
        best_tid, best_sc = ranked[0]

        if len(high) >= 2:
            overlap += 1
            samples.append(
                SpeakerTimelineSample(round(t_s, 3), best_tid, round(best_sc, 3), "overlapping")
            )
            continue

        if best_sc < silence_thresh:
            off_screen += 1
            samples.append(
                SpeakerTimelineSample(round(t_s, 3), None, round(best_sc, 3), "off_screen")
            )
            continue

        if best_sc < speak_thresh:
            uncertain += 1
            samples.append(
                SpeakerTimelineSample(round(t_s, 3), best_tid, round(best_sc, 3), "uncertain")
            )
            continue

        # Hysteresis hold to avoid rapid speaker switching
        if cur_dominant is None or cur_dominant not in active:
            cur_dominant = best_tid
            challenger = None
            challenger_streak = 0
        elif best_tid != cur_dominant:
            if challenger == best_tid:
                challenger_streak += 1
            else:
                challenger = best_tid
                challenger_streak = 1
            if challenger_streak >= min_hold_samples:
                cur_dominant = best_tid
                challenger = None
                challenger_streak = 0
        else:
            challenger = None
            challenger_streak = 0

        track_counts[cur_dominant] = track_counts.get(cur_dominant, 0) + 1
        samples.append(
            SpeakerTimelineSample(
                round(t_s, 3), cur_dominant, round(active.get(cur_dominant, best_sc), 3), "speaking"
            )
        )

    total = max(1, len(samples))
    dominant = max(track_counts, key=lambda k: track_counts[k]) if track_counts else None
    return ActiveSpeakerResult(
        backend="proxy_lip_rms",
        verified_speaker_identity=False,
        samples=samples,
        dominant_track_id=dominant,
        off_screen_ratio=round(off_screen / total, 3),
        overlap_ratio=round(overlap / total, 3),
        uncertain_ratio=round(uncertain / total, 3),
        note=(
            "Proxy correlation (lower-face motion vs audio RMS) with EMA+hysteresis. "
            "NOT verified TalkNet/LR-ASD speaker identity."
        ),
    )


def load_asd_backend(backend: str, model_path: Path | None = None) -> str:
    """Validate requested ASD backend; never silently pretend missing weights are loaded."""
    norm = (backend or "proxy").lower()
    if norm in {"proxy", "proxy_lip_rms", "auto"}:
        return "proxy_lip_rms"
    if norm in ASD_MODEL_REGISTRY:
        if model_path is None or not model_path.is_file():
            raise ForgeError(
                f"ASD backend '{norm}' requires verified local weights (--asd-model); "
                "use 'proxy' fallback until model is installed."
            )
        return norm
    raise ForgeError(f"Unsupported ASD backend: {backend}")
