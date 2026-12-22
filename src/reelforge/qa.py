"""Unified Phase 7 Quality Assurance engine: checks, severity gates, and Quality Index."""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .audio_dsp import measure_loudness
from .core import US, Clip, ForgeError, Transcript
from .creative import CreativeTimeline
from .media import input_args, probe
from .vision import VisionPlan

QA_POLICY_VERSION = "qa-policy-v1"

SEVERITIES = frozenset({"critical", "error", "warning", "info"})
CHECK_STATUSES = frozenset({"passed", "failed", "skipped", "unsupported", "inconclusive"})
CLASSIFICATIONS = frozenset(
    {
        "verified",
        "verified_with_warnings",
        "human_review_required",
        "repair_failed",
        "rejected",
    }
)


@dataclass(frozen=True)
class QualityPolicy:
    version: str = QA_POLICY_VERSION
    target_lufs: float = -14.0
    lufs_tolerance: float = 2.0
    max_true_peak_dbtp: float = -1.0
    max_reading_speed_cps: float = 24.0
    min_caption_duration_s: float = 0.25
    max_av_start_offset_s: float = 0.08
    max_av_duration_diff_s: float = 0.12
    max_duration_drift_s: float = 0.15
    max_repair_attempts: int = 2
    weights: dict[str, float] = field(
        default_factory=lambda: {
            "editorial": 0.25,
            "visual": 0.20,
            "caption": 0.20,
            "audio": 0.15,
            "technical": 0.10,
            "creative": 0.10,
        }
    )


@dataclass(frozen=True)
class QualityFinding:
    check_id: str
    category: str
    severity: str  # critical, error, warning, info
    status: str  # passed, failed, skipped, unsupported, inconclusive
    message: str
    measured: Any = None
    threshold: Any = None
    timestamps_s: list[float] = field(default_factory=list)
    confidence: float = 1.0
    remediation: str = ""


@dataclass(frozen=True)
class QualityCheck:
    id: str
    category: str
    status: str  # passed, failed, skipped, unsupported, inconclusive
    score: float | None  # [0, 100] when evidence available, else None
    findings: list[QualityFinding] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RepairAction:
    target: str
    action: str
    reason: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RepairAttempt:
    attempt: int
    actions: list[RepairAction]
    resolved_findings: list[str] = field(default_factory=list)
    remaining_findings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class QualityReport:
    schema_version: int
    policy_version: str
    classification: str
    quality_index: float | None
    category_scores: dict[str, float | None]
    evidence_coverage: float
    checks: list[QualityCheck]
    findings: list[QualityFinding]
    repair_history: list[RepairAttempt] = field(default_factory=list)
    duration_ms: float = 0.0
    note: str = (
        "Editorial scores are heuristic indicators, NOT validated virality probabilities. "
        "Skipped/unavailable checks are excluded from averages rather than marked passed."
    )


def _detect_black_and_freeze(
    video_path: Path, total_duration_s: float = 0.0
) -> tuple[float, float]:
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
    # FFmpeg omits freeze_duration when a freeze runs all the way to EOF.
    if len(freeze_starts) > len(freeze_durs) and total_duration_s > 0:
        freeze_s += max(0.0, total_duration_s - freeze_starts[-1])
    return round(black_s, 3), round(freeze_s, 3)


def check_technical(
    video_path: Path,
    expected_duration_s: float,
    policy: QualityPolicy,
    creative: CreativeTimeline | None = None,
    *,
    deep_decode: bool = True,
) -> QualityCheck:
    findings: list[QualityFinding] = []
    if not video_path.is_file() or video_path.stat().st_size == 0:
        findings.append(
            QualityFinding(
                "tech_file_exists",
                "technical",
                "critical",
                "failed",
                "Output video missing or empty",
                remediation="Re-render clip from source",
            )
        )
        return QualityCheck("technical", "technical", "failed", 0.0, findings)

    try:
        meta = probe(video_path)
    except ForgeError as exc:
        findings.append(
            QualityFinding(
                "tech_probe",
                "technical",
                "critical",
                "failed",
                f"Corrupt or unplayable media container: {exc}",
                remediation="Re-render clip from source",
            )
        )
        return QualityCheck("technical", "technical", "failed", 0.0, findings)

    video, audio = meta["video"], meta["audio"]
    w, h = int(video["width"]), int(video["height"])
    dur_s = meta["duration"] / US
    pix_fmt = str(video.get("pix_fmt", ""))
    v_codec = str(video.get("codec_name", ""))
    a_codec = str(audio.get("codec_name", ""))
    av_start_diff = abs(float(video.get("start_time", 0)) - float(audio.get("start_time", 0)))
    av_dur_diff = abs(float(video["duration"]) - float(audio["duration"]))

    score = 100.0
    if (w, h) != (1080, 1920):
        score -= 50.0
        findings.append(
            QualityFinding(
                "tech_resolution",
                "technical",
                "critical",
                "failed",
                f"Unexpected resolution {w}x{h}",
                f"{w}x{h}",
                "1080x1920",
            )
        )
    if v_codec != "h264" or a_codec != "aac" or pix_fmt not in {"yuv420p", "yuvj420p"}:
        score -= 40.0
        findings.append(
            QualityFinding(
                "tech_codecs",
                "technical",
                "critical",
                "failed",
                f"Unexpected codecs/pix_fmt: {v_codec}/{a_codec}/{pix_fmt}",
                f"{v_codec}/{a_codec}/{pix_fmt}",
                "h264/aac/yuv420p|yuvj420p",
            )
        )
    if abs(dur_s - expected_duration_s) > policy.max_duration_drift_s:
        score -= 25.0
        findings.append(
            QualityFinding(
                "tech_duration",
                "technical",
                "error",
                "failed",
                f"Output duration drift ({dur_s:.3f}s vs {expected_duration_s:.3f}s)",
                round(dur_s, 3),
                round(expected_duration_s, 3),
            )
        )
    if av_start_diff > policy.max_av_start_offset_s:
        score -= 25.0
        findings.append(
            QualityFinding(
                "tech_av_start",
                "technical",
                "error",
                "failed",
                f"A/V start offset {av_start_diff:.4f}s exceeds limit",
                round(av_start_diff, 4),
                policy.max_av_start_offset_s,
            )
        )
    if av_dur_diff > policy.max_av_duration_diff_s:
        score -= 20.0
        findings.append(
            QualityFinding(
                "tech_av_duration",
                "technical",
                "warning",
                "failed",
                f"A/V duration mismatch {av_dur_diff:.4f}s",
                round(av_dur_diff, 4),
                policy.max_av_duration_diff_s,
            )
        )

    black_s, freeze_s = 0.0, 0.0
    intentional_fade = creative is not None and (
        creative.transition_in.kind == "fade_black" or creative.transition_out.kind == "fade_black"
    )
    if deep_decode:
        try:
            black_s, freeze_s = _detect_black_and_freeze(video_path, dur_s)
            black_allow = 1.2 if intentional_fade else max(0.5, dur_s * 0.12)
            if black_s > black_allow:
                score -= 20.0
                findings.append(
                    QualityFinding(
                        "tech_black_frames",
                        "technical",
                        "warning" if intentional_fade else "error",
                        "failed",
                        f"Detected {black_s:.2f}s of black frames",
                        black_s,
                        round(black_allow, 2),
                    )
                )
            has_freeze_fx = creative is not None and any(
                e.kind == "freeze_emphasis" for e in creative.effects
            )
            if not has_freeze_fx and freeze_s > max(2.5, dur_s * 0.65):
                score -= 10.0
                findings.append(
                    QualityFinding(
                        "tech_frozen_frames",
                        "technical",
                        "warning",
                        "failed",
                        f"Detected {freeze_s:.2f}s of frozen frames (may be static slide)",
                        freeze_s,
                        round(max(2.5, dur_s * 0.65), 2),
                    )
                )
        except (OSError, subprocess.TimeoutExpired):
            findings.append(
                QualityFinding(
                    "tech_deep_decode",
                    "technical",
                    "info",
                    "inconclusive",
                    "Black/freeze decode check timed out",
                )
            )

    status = "failed" if any(f.severity in {"critical", "error"} for f in findings) else "passed"
    return QualityCheck(
        "technical",
        "technical",
        status,
        max(0.0, round(score, 1)),
        findings,
        {
            "resolution": f"{w}x{h}",
            "duration_s": round(dur_s, 3),
            "av_start_offset_s": round(av_start_diff, 4),
            "av_duration_diff_s": round(av_dur_diff, 4),
            "black_seconds": black_s,
            "freeze_seconds": freeze_s,
        },
    )


def _parse_srt_time(ts: str) -> float:
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def check_captions(
    srt_path: Path | None, ass_path: Path | None, policy: QualityPolicy
) -> QualityCheck:
    findings: list[QualityFinding] = []
    if srt_path is None or not srt_path.is_file():
        findings.append(
            QualityFinding(
                "cap_missing",
                "caption",
                "error",
                "failed",
                "Missing SRT caption artifact",
                remediation="Regenerate captions before render",
            )
        )
        return QualityCheck("caption", "caption", "failed", 0.0, findings)

    text = srt_path.read_text(errors="replace").strip()
    if not text:
        findings.append(
            QualityFinding(
                "cap_empty",
                "caption",
                "error",
                "failed",
                "Empty SRT caption file",
                remediation="Check transcript alignment",
            )
        )
        return QualityCheck("caption", "caption", "failed", 0.0, findings)

    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    prev_end = 0.0
    max_cps = 0.0
    overlaps = 0
    short_cues = 0
    score = 100.0

    for blk in blocks:
        lines = blk.splitlines()
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        t0_s, t1_s = [p.strip() for p in lines[1].split("-->")]
        try:
            start_s, end_s = _parse_srt_time(t0_s), _parse_srt_time(t1_s)
        except ValueError:
            score -= 20.0
            findings.append(
                QualityFinding(
                    "cap_bad_timestamp",
                    "caption",
                    "error",
                    "failed",
                    f"Malformed SRT timestamp: {lines[1]}",
                )
            )
            continue
        if start_s < prev_end - 0.05:
            overlaps += 1
        prev_end = max(prev_end, end_s)
        dur = max(0.01, end_s - start_s)
        body = " ".join(lines[2:])
        cps = len(body) / dur
        max_cps = max(max_cps, cps)
        if dur < policy.min_caption_duration_s:
            short_cues += 1

    if overlaps > 0:
        score -= 20.0
        findings.append(
            QualityFinding(
                "cap_overlap",
                "caption",
                "error",
                "failed",
                f"Detected {overlaps} overlapping caption cues",
                overlaps,
                0,
                remediation="Re-segment caption groups",
            )
        )
    if max_cps > policy.max_reading_speed_cps:
        score -= 10.0
        findings.append(
            QualityFinding(
                "cap_reading_speed",
                "caption",
                "warning",
                "failed",
                f"Peak reading speed {max_cps:.1f} chars/s exceeds {policy.max_reading_speed_cps:.1f}",
                round(max_cps, 1),
                policy.max_reading_speed_cps,
                remediation="Switch to clean_minimal preset or split dense phrases",
            )
        )
    if short_cues > 0:
        score -= 5.0
        findings.append(
            QualityFinding(
                "cap_short_cue",
                "caption",
                "info",
                "failed",
                f"{short_cues} caption cues shorter than {policy.min_caption_duration_s:.2f}s",
                short_cues,
                0,
            )
        )

    if ass_path is not None and ass_path.is_file():
        ass_text = ass_path.read_text(errors="replace")
        if "PlayResX: 1080" not in ass_text or "PlayResY: 1920" not in ass_text:
            score -= 15.0
            findings.append(
                QualityFinding(
                    "cap_safe_canvas",
                    "caption",
                    "error",
                    "failed",
                    "ASS PlayRes does not match 1080x1920",
                )
            )

    status = "failed" if any(f.severity in {"critical", "error"} for f in findings) else "passed"
    return QualityCheck(
        "caption",
        "caption",
        status,
        max(0.0, round(score, 1)),
        findings,
        {"cue_count": len(blocks), "max_cps": round(max_cps, 1), "overlaps": overlaps},
    )


def check_audio(video_path: Path, policy: QualityPolicy) -> QualityCheck:
    findings: list[QualityFinding] = []
    try:
        lr = measure_loudness(
            video_path,
            target_lufs=policy.target_lufs,
            max_true_peak=policy.max_true_peak_dbtp,
        )
    except ForgeError as exc:
        findings.append(
            QualityFinding(
                "audio_probe",
                "audio",
                "error",
                "inconclusive",
                f"Could not measure audio loudness: {exc}",
            )
        )
        return QualityCheck("audio", "audio", "inconclusive", None, findings)

    score = 100.0
    if lr.true_peak_dbtp > policy.max_true_peak_dbtp:
        sev = "error" if lr.true_peak_dbtp > -0.1 else "warning"
        score -= 30.0 if sev == "error" else 15.0
        findings.append(
            QualityFinding(
                "audio_true_peak",
                "audio",
                sev,
                "failed",
                f"True peak {lr.true_peak_dbtp:.2f} dBTP exceeds {policy.max_true_peak_dbtp:.2f} dBTP",
                lr.true_peak_dbtp,
                policy.max_true_peak_dbtp,
                remediation="Lower true_peak_dbtp headroom and re-encode with alimiter level=0",
            )
        )
    if abs(lr.integrated_lufs - policy.target_lufs) > policy.lufs_tolerance:
        score -= 20.0
        findings.append(
            QualityFinding(
                "audio_lufs",
                "audio",
                "warning",
                "failed",
                f"Integrated loudness {lr.integrated_lufs:.2f} LUFS outside target {policy.target_lufs:.1f}±{policy.lufs_tolerance:.1f}",
                lr.integrated_lufs,
                policy.target_lufs,
                remediation="Apply conservative loudness normalization",
            )
        )
    status = "failed" if any(f.severity in {"critical", "error"} for f in findings) else "passed"
    return QualityCheck("audio", "audio", status, max(0.0, round(score, 1)), findings, asdict(lr))


def check_visual(video_path: Path, vision_plan: VisionPlan | None) -> QualityCheck:
    findings: list[QualityFinding] = []
    score = 100.0
    evidence: dict[str, Any] = {}

    if vision_plan is not None and vision_plan.stability is not None:
        st = vision_plan.stability
        evidence["stability"] = asdict(st)
        if st.reversal_count >= 5:
            score -= 20.0
            findings.append(
                QualityFinding(
                    "vis_jitter",
                    "visual",
                    "warning",
                    "failed",
                    f"High crop direction reversals ({st.reversal_count})",
                    st.reversal_count,
                    4,
                    remediation="Switch to stable fit layout",
                )
            )
        if st.max_pan_px_per_s > 450.0:
            score -= 15.0
            findings.append(
                QualityFinding(
                    "vis_fast_pan",
                    "visual",
                    "warning",
                    "failed",
                    f"Fast camera pan {st.max_pan_px_per_s:.1f} px/s",
                    st.max_pan_px_per_s,
                    450.0,
                    remediation="Clamp pan velocity or switch to fit layout",
                )
            )
        if (
            vision_plan.layout in {"center", "dynamic_crop"}
            and vision_plan.total_samples > 0
            and (vision_plan.multi_face_wide_samples / vision_plan.total_samples) > 0.45
        ):
            score -= 35.0
            findings.append(
                QualityFinding(
                    "vis_speaker_cropped",
                    "visual",
                    "error",
                    "failed",
                    "Single-person crop cuts off second speaker in wide two-shot",
                    remediation="Switch layout to split_vertical or fit",
                )
            )

    # Sample 3 frames for gross brightness/darkness check
    cap = cv2.VideoCapture(str(video_path))
    if cap.isOpened():
        try:
            n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            lumas: list[float] = []
            for frac in (0.2, 0.5, 0.8):
                if n_frames > 0:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(n_frames * frac))
                ret, frame = cap.read()
                if ret:
                    lumas.append(float(np.mean(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))))
            if lumas:
                mean_luma = round(float(np.mean(lumas)), 1)
                evidence["mean_luma"] = mean_luma
                if mean_luma < 12.0:
                    score -= 15.0
                    findings.append(
                        QualityFinding(
                            "vis_too_dark",
                            "visual",
                            "warning",
                            "failed",
                            f"Sampled frames very dark (mean luma {mean_luma})",
                            mean_luma,
                            12.0,
                        )
                    )
        finally:
            cap.release()
    else:
        return QualityCheck("visual", "visual", "inconclusive", None, findings, evidence)

    status = "failed" if any(f.severity in {"critical", "error"} for f in findings) else "passed"
    return QualityCheck("visual", "visual", status, max(0.0, round(score, 1)), findings, evidence)


def check_editorial(clip: Clip) -> QualityCheck:
    findings: list[QualityFinding] = []
    score = 80.0
    reasons_text = " ".join(clip.reasons).lower()
    if "hook:none" in reasons_text:
        score -= 15.0
        findings.append(
            QualityFinding(
                "ed_weak_hook",
                "editorial",
                "info",
                "failed",
                "No explicit opening hook marker detected",
                confidence=0.6,
            )
        )
    if "penalty:context_dependent_opening" in reasons_text:
        score -= 20.0
        findings.append(
            QualityFinding(
                "ed_context_open",
                "editorial",
                "warning",
                "failed",
                "Opening may depend on prior context",
                confidence=0.7,
            )
        )
    if "narrative:" in reasons_text:
        score += 15.0
    return QualityCheck(
        "editorial",
        "editorial",
        "passed",
        max(0.0, min(100.0, round(score, 1))),
        findings,
        {"reasons": clip.reasons},
    )


def check_creative_consistency(
    creative: CreativeTimeline | None, vision_plan: VisionPlan | None
) -> QualityCheck:
    if creative is None:
        return QualityCheck("creative", "creative", "skipped", None, [])
    findings: list[QualityFinding] = []
    score = 100.0
    try:
        creative.validate()
    except ForgeError as exc:
        findings.append(
            QualityFinding(
                "cr_invalid", "creative", "error", "failed", f"Invalid creative timeline: {exc}"
            )
        )
        return QualityCheck("creative", "creative", "failed", 0.0, findings)

    eff_layout = vision_plan.layout if vision_plan is not None else creative.framing
    if eff_layout in {"split_vertical", "pip", "fit", "group"} and any(
        ef.kind == "punch_in" for ef in creative.effects
    ):
        score -= 30.0
        findings.append(
            QualityFinding(
                "cr_zoom_conflict",
                "creative",
                "error",
                "failed",
                f"punch_in effect conflicts with {eff_layout} layout",
                remediation="Remove punch_in effect for multi-panel/fit layouts",
            )
        )
    if len(creative.effects) > 5:
        score -= 15.0
        findings.append(
            QualityFinding(
                "cr_excess_effects",
                "creative",
                "warning",
                "failed",
                f"High effect count ({len(creative.effects)})",
                remediation="Trim lowest-priority creative effects",
            )
        )
    status = "failed" if any(f.severity in {"critical", "error"} for f in findings) else "passed"
    return QualityCheck("creative", "creative", status, max(0.0, round(score, 1)), findings)


def run_full_qa(
    video_path: Path,
    *,
    expected_duration_s: float,
    clip: Clip,
    srt_path: Path | None = None,
    ass_path: Path | None = None,
    vision_plan: VisionPlan | None = None,
    creative: CreativeTimeline | None = None,
    transcript: Transcript | None = None,
    policy: QualityPolicy | None = None,
    repair_history: list[RepairAttempt] | None = None,
    deep_decode: bool = True,
) -> QualityReport:
    t0 = time.monotonic()
    pol = policy or QualityPolicy()
    checks = [
        check_technical(video_path, expected_duration_s, pol, creative, deep_decode=deep_decode),
        check_captions(srt_path, ass_path, pol),
        check_visual(video_path, vision_plan),
        check_audio(video_path, pol),
        check_editorial(clip),
        check_creative_consistency(creative, vision_plan),
    ]
    all_findings = [f for chk in checks for f in chk.findings]
    cat_scores: dict[str, float | None] = {chk.category: chk.score for chk in checks}

    # Weighted index ONLY across categories with actual evidence (never fabricate missing scores!)
    num, den = 0.0, 0.0
    available_cats = 0
    for chk in checks:
        if chk.score is not None:
            w = pol.weights.get(chk.category, 0.0)
            num += w * chk.score
            den += w
            available_cats += 1
    q_index = round(num / den, 1) if den > 0 else None
    coverage = round(available_cats / max(1, len(checks)), 2)

    has_critical = any(f.severity == "critical" and f.status == "failed" for f in all_findings)
    has_error = any(f.severity == "error" and f.status == "failed" for f in all_findings)
    has_warning = any(f.severity == "warning" and f.status == "failed" for f in all_findings)

    if has_critical:
        classification = "repair_failed" if repair_history else "rejected"
    elif has_error:
        classification = "repair_failed" if repair_history else "human_review_required"
    elif has_warning:
        classification = "verified_with_warnings"
    else:
        classification = "verified"

    return QualityReport(
        schema_version=1,
        policy_version=pol.version,
        classification=classification,
        quality_index=q_index,
        category_scores=cat_scores,
        evidence_coverage=coverage,
        checks=checks,
        findings=all_findings,
        repair_history=list(repair_history or ()),
        duration_ms=round((time.monotonic() - t0) * 1000, 1),
    )


def audit_job_reels(clips: list[Clip], bundles: list[dict[str, Any]]) -> list[str]:
    """Audit job-level multi-reel consistency (duplicates, excessive overlap, missing files)."""
    issues: list[str] = []
    for i in range(len(clips)):
        for j in range(i + 1, len(clips)):
            a, b = clips[i], clips[j]
            ov = max(0, min(a.end, b.end) - max(a.start, b.start))
            min_len = max(1, min(a.end - a.start, b.end - b.start))
            if ov / min_len >= 0.5:
                issues.append(f"reel_overlap:{i + 1}_{j + 1}")
    resolutions: set[str] = set()
    for bundle in bundles:
        checks = bundle.get("qc_report", {}).get("checks", {})
        res = checks.get("resolution")
        if not res and checks.get("width") and checks.get("height"):
            res = f"{checks['width']}x{checks['height']}"
        if not res:
            for chk in bundle.get("quality_report", {}).get("checks", []):
                if chk.get("id") == "technical" and chk.get("evidence", {}).get("resolution"):
                    res = str(chk["evidence"]["resolution"])
        if res:
            resolutions.add(str(res))
    if len(resolutions) > 1:
        issues.append(f"inconsistent_resolutions:{sorted(resolutions)}")
    return issues
