"""Lightweight multimodal audio/vision feature extraction (no heavy models required)."""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .core import US, Clip
from .vision import VisionPlan


@dataclass(frozen=True)
class AudioFeatures:
    rms_energy: float  # Normalized [0, 1] relative to full-clip scale
    energy_variation: float  # Dynamic range indicator [0, 1]
    pitch_variation_proxy: float  # Normalized F0 std / ZCR variation proxy [0, 1]
    silence_ratio: float
    pause_count: int
    longest_pause_s: float
    energy_burst_candidates: int  # Heuristic broadband surges (NOT verified laughter/applause)


@dataclass(frozen=True)
class ActiveSpeakerProbe:
    """Feasibility probe correlating lower-face motion with audio RMS envelope."""

    correlation: float
    status: str
    note: str = (
        "Lip-region motion vs audio RMS proxy only; NOT verified speaker identity. "
        "Dedicated TalkNet/LR-ASD model required for true active-speaker detection (Phase 4)."
    )


@dataclass(frozen=True)
class MultimodalSummary:
    audio: AudioFeatures | None
    visual_suitability: float  # [0, 1]
    face_presence_ratio: float
    scene_cuts: int
    active_speaker_probe: ActiveSpeakerProbe | None = None


def load_pcm16_mono(wav_path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(wav_path), "rb") as wav:
        sr = wav.getframerate()
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        raw = wav.readframes(wav.getnframes())
    if width != 2:
        raise ValueError("Expected PCM16 WAV")
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)
    return arr, sr


def load_pcm16_window(wav_path: Path, start_us: int, end_us: int) -> tuple[np.ndarray, int]:
    """Read only the requested [start_us, end_us) slice from a PCM16 WAV (bounded memory)."""
    with wave.open(str(wav_path), "rb") as wav:
        sr = wav.getframerate()
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        total_frames = wav.getnframes()
        if width != 2:
            raise ValueError("Expected PCM16 WAV")
        s_frame = max(0, min(total_frames, round(start_us / US * sr)))
        e_frame = max(s_frame, min(total_frames, round(end_us / US * sr)))
        if e_frame == s_frame:
            return np.empty(0, dtype=np.float32), sr
        wav.setpos(s_frame)
        raw = wav.readframes(e_frame - s_frame)
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)
    return arr, sr


def extract_audio_features_from_wav(
    wav_path: Path,
    start_us: int,
    end_us: int,
    *,
    frame_ms: int = 40,
) -> AudioFeatures:
    """Compute acoustic features using bounded windowed WAV reads instead of full-file load."""
    seg, sr = load_pcm16_window(wav_path, start_us, end_us)
    if len(seg) == 0:
        return AudioFeatures(0.0, 0.0, 0.0, 1.0, 0, 0.0, 0)
    return extract_audio_features(seg, sr, 0, round(len(seg) / sr * US), frame_ms=frame_ms)


def extract_audio_features(
    samples: np.ndarray,
    sample_rate: int,
    start_us: int,
    end_us: int,
    *,
    frame_ms: int = 40,
) -> AudioFeatures:
    """Compute lightweight acoustic indicators for a clip window."""
    s_idx = max(0, round(start_us / US * sample_rate))
    e_idx = min(len(samples), round(end_us / US * sample_rate))
    seg = samples[s_idx:e_idx]
    if len(seg) < max(1, sample_rate // 10):
        return AudioFeatures(0.0, 0.0, 0.0, 1.0, 0, 0.0, 0)

    hop = max(1, round(sample_rate * frame_ms / 1000))
    n_frames = len(seg) // hop
    if n_frames == 0:
        return AudioFeatures(0.0, 0.0, 0.0, 1.0, 0, 0.0, 0)

    framed = seg[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(framed * framed, axis=1) + 1e-12)
    zcr = np.mean(np.abs(np.diff(np.signbit(framed), axis=1)), axis=1)

    mean_rms = float(rms.mean())
    rms_norm = min(1.0, mean_rms / 0.12)
    dyn_var = min(1.0, float(rms.std()) / max(1e-5, mean_rms))

    # Silence detection (< 0.012 RMS amplitude ~ -38 dBFS)
    silent_mask = rms < 0.012
    silence_ratio = float(silent_mask.mean())
    pause_count = 0
    longest_run = 0
    cur_run = 0
    for is_sil in silent_mask:
        if is_sil:
            cur_run += 1
            longest_run = max(longest_run, cur_run)
        else:
            if cur_run >= max(2, round(250 / frame_ms)):
                pause_count += 1
            cur_run = 0
    if cur_run >= max(2, round(250 / frame_ms)):
        pause_count += 1
    longest_pause_s = round(longest_run * frame_ms / 1000.0, 3)

    # Pitch variation proxy via voiced-frame autocorrelation F0 + ZCR variability
    f0_vals: list[float] = []
    min_lag = max(1, sample_rate // 350)
    max_lag = min(hop - 2, sample_rate // 80)
    if max_lag > min_lag:
        for i in range(0, n_frames, 3):  # Sample every ~120ms for speed
            if silent_mask[i]:
                continue
            frame = framed[i] - framed[i].mean()
            ac = np.correlate(frame, frame, mode="full")[hop - 1 :]
            if ac[0] <= 1e-6:
                continue
            window = ac[min_lag:max_lag]
            if len(window) == 0:
                continue
            peak_idx = int(np.argmax(window))
            if window[peak_idx] / ac[0] > 0.35:
                f0_vals.append(sample_rate / float(peak_idx + min_lag))
    if len(f0_vals) >= 3:
        f0_arr = np.array(f0_vals, dtype=np.float32)
        pitch_proxy = min(1.0, float(f0_arr.std()) / max(1.0, float(f0_arr.mean()) * 0.35))
    else:
        pitch_proxy = min(1.0, float(zcr.std()) / 0.15)

    # Heuristic broadband burst candidates (high RMS + elevated ZCR)
    burst_thresh = max(0.08, mean_rms * 2.2)
    bursts = int(np.sum((rms > burst_thresh) & (zcr > 0.12)))

    return AudioFeatures(
        rms_energy=round(rms_norm, 3),
        energy_variation=round(dyn_var, 3),
        pitch_variation_proxy=round(pitch_proxy, 3),
        silence_ratio=round(silence_ratio, 3),
        pause_count=pause_count,
        longest_pause_s=longest_pause_s,
        energy_burst_candidates=bursts,
    )


def probe_active_speaker_proxy(
    video_path: Path,
    audio_samples: np.ndarray,
    sample_rate: int,
    clip: Clip,
    *,
    sample_fps: float = 5.0,
    audio_offset_s: float = 0.0,
) -> ActiveSpeakerProbe:
    """Measure synchronized center/lower-face visual motion vs audio RMS energy."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return ActiveSpeakerProbe(0.0, "unavailable")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        start_s = clip.start / US
        end_s = clip.end / US
        cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)
        step = max(1, round(fps / sample_fps))
        motions: list[float] = []
        energies: list[float] = []
        prev_roi: np.ndarray | None = None
        frame_idx = 0
        while start_s + frame_idx / fps <= end_s:
            ret, frame = cap.read()
            if not ret:
                break
            if frame_idx % step == 0:
                h, w = frame.shape[:2]
                roi = cv2.cvtColor(
                    frame[int(h * 0.35) : int(h * 0.8), int(w * 0.25) : int(w * 0.75)],
                    cv2.COLOR_BGR2GRAY,
                )
                roi = cv2.resize(roi, (64, 48))
                if prev_roi is not None:
                    diff = float(np.mean(cv2.absdiff(prev_roi, roi))) / 255.0
                    t_s = start_s + frame_idx / fps
                    t_audio = t_s - audio_offset_s
                    a0 = max(0, round((t_audio - 0.1) * sample_rate))
                    a1 = min(len(audio_samples), round((t_audio + 0.1) * sample_rate))
                    if a1 > a0:
                        rms = float(np.sqrt(np.mean(audio_samples[a0:a1] ** 2)))
                        motions.append(diff)
                        energies.append(rms)
                prev_roi = roi
            frame_idx += 1
        if len(motions) < 5 or np.std(motions) < 1e-6 or np.std(energies) < 1e-6:
            return ActiveSpeakerProbe(0.0, "insufficient_signal")
        corr = float(np.corrcoef(motions, energies)[0, 1])
        return ActiveSpeakerProbe(round(corr, 3), "proxy_measured")
    finally:
        cap.release()


def summarize_multimodal(
    audio: AudioFeatures | None,
    vision: VisionPlan | None,
    active_speaker_probe: ActiveSpeakerProbe | None = None,
) -> MultimodalSummary:
    if vision is None:
        face_ratio = 0.0
        vis_suit = 0.5
        cuts = 0
    else:
        total = max(1, vision.total_samples)
        face_ratio = round(1.0 - vision.no_face_samples / total, 3)
        cuts = len(vision.scene_cuts_s)
        vis_suit = 0.65 if vision.layout == "fit" else 0.85
        if face_ratio > 0.7:
            vis_suit = min(1.0, vis_suit + 0.15)
        if cuts > 6:
            vis_suit = max(0.3, vis_suit - 0.1)
    return MultimodalSummary(
        audio=audio,
        visual_suitability=round(vis_suit, 3),
        face_presence_ratio=face_ratio,
        scene_cuts=cuts,
        active_speaker_probe=active_speaker_probe,
    )
