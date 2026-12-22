"""Phase 7 fault-injection evaluation corpus, repair proof, and QA latency benchmark."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from reelforge.core import US, Clip  # noqa: E402
from reelforge.creative import (  # noqa: E402
    CreativeTimeline,
    EffectEvent,
    TransitionEvent,
    build_default_creative,
)
from reelforge.qa import (  # noqa: E402
    QualityPolicy,
    audit_job_reels,
    check_audio,
    check_captions,
    check_creative_consistency,
    check_technical,
    check_visual,
    run_full_qa,
)
from reelforge.repair import plan_repairs  # noqa: E402
from reelforge.vision import CropStability, VisionPlan  # noqa: E402


def _ff(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def _make_clean_clip(path: Path, dur: float = 3.0, color: str = "steelblue") -> None:
    _ff(
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=1080x1920:rate=30:duration={dur}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={dur}",
            "-af",
            "loudnorm=I=-14:TP=-2.0:LRA=7,alimiter=limit=0.79:level=0:attack=5:release=50",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            str(path),
        ]
    )


def _write_srt(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def main() -> None:
    out_dir = ROOT / "evidence" / "phase7"
    out_dir.mkdir(parents=True, exist_ok=True)
    pol = QualityPolicy()
    clip = Clip(0, 3 * US, 3.8, ["hook:question", "narrative:complete"], "Why do captions matter?")

    # Fixtures
    clean = out_dir / "clean.mp4"
    _make_clean_clip(clean, 3.0)

    fade_ctrl = out_dir / "intentional_fade.mp4"
    _ff(
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1080x1920:rate=30:duration=3.0",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=3.0",
            "-vf",
            "fade=t=in:st=0:d=0.45,fade=t=out:st=2.55:d=0.45",
            "-af",
            "loudnorm=I=-14:TP=-2.0:LRA=7,alimiter=limit=0.79:level=0:attack=5:release=50",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            str(fade_ctrl),
        ]
    )

    black_bad = out_dir / "defect_black.mp4"
    _ff(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=1080x1920:r=30:d=3.0",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=3.0",
            "-af",
            "loudnorm=I=-14:TP=-2.0:LRA=7,alimiter=limit=0.79:level=0:attack=5:release=50",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            str(black_bad),
        ]
    )

    freeze_bad = out_dir / "defect_freeze.mp4"
    _ff(
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=royalblue:s=1080x1920:r=30:d=4.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=4.5",
            "-af",
            "loudnorm=I=-14:TP=-2.0:LRA=7,alimiter=limit=0.79:level=0:attack=5:release=50",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            str(freeze_bad),
        ]
    )

    clip_audio = out_dir / "defect_clipping.mp4"
    _ff(
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1080x1920:rate=30:duration=3.0",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=3.0",
            "-af",
            "volume=20dB",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            str(clip_audio),
        ]
    )

    clip_audio_fixed = out_dir / "defect_clipping_repaired.mp4"
    _ff(
        [
            "-i",
            str(clip_audio),
            "-c:v",
            "copy",
            "-af",
            "loudnorm=I=-14:TP=-2.5:LRA=7,alimiter=limit=0.74:level=0:attack=5:release=50",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            str(clip_audio_fixed),
        ]
    )

    corrupt = out_dir / "defect_corrupt.mp4"
    corrupt.write_bytes(b"not a valid mp4 container" * 32)
    missing = out_dir / "does_not_exist.mp4"

    good_srt = _write_srt(
        out_dir / "good.srt",
        "1\n00:00:00,000 --> 00:00:01,500\nWhy do captions\n\n"
        "2\n00:00:01,600 --> 00:00:02,900\nmatter so much?\n",
    )
    empty_srt = _write_srt(out_dir / "empty.srt", "")
    overlap_srt = _write_srt(
        out_dir / "overlap.srt",
        "1\n00:00:00,000 --> 00:00:02,000\nFirst line here\n\n"
        "2\n00:00:01,000 --> 00:00:02,800\nOverlapping line\n",
    )
    fast_srt = _write_srt(
        out_dir / "fast.srt",
        "1\n00:00:00,000 --> 00:00:01,000\n"
        "This caption has way too many characters packed inside a single short second!\n",
    )

    # Fault matrix: (name, expected_defect, fn -> (detected_ids, classification, repair_actions))
    cases: list[dict] = []

    def record(
        name: str, expected_id: str | None, rep, creative_obj: CreativeTimeline | None = None
    ):
        failed_ids = [f.check_id for f in rep.findings if f.status == "failed"]
        if expected_id is None:
            tp = fp = fn = 0
            tn = (
                1
                if not any(
                    f.severity in {"critical", "error"} and f.status == "failed"
                    for f in rep.findings
                )
                else 0
            )
            if tn == 0:
                fp = 1
        else:
            hit = expected_id in failed_ids
            tp, fp, fn, tn = (1, 0, 0, 0) if hit else (0, 0, 1, 0)
        actions = []
        if creative_obj is not None:
            _, acts = plan_repairs(rep.findings, creative_obj)
            actions = [a.action for a in acts]
        cases.append(
            {
                "case": name,
                "expected_defect": expected_id,
                "detected_ids": failed_ids,
                "classification": rep.classification,
                "quality_index": rep.quality_index,
                "evidence_coverage": rep.evidence_coverage,
                "repair_actions": actions,
                "duration_ms": rep.duration_ms,
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "tn": tn,
            }
        )

    base_creative = build_default_creative(3 * US, framing="fit", caption_preset="clean_minimal")
    fade_creative = CreativeTimeline(
        duration_us=3 * US,
        framing="fit",
        caption_preset="clean_minimal",
        transition_in=TransitionEvent("fade_black", 450_000),
        transition_out=TransitionEvent("fade_black", 450_000),
    )

    record(
        "clean_control",
        None,
        run_full_qa(
            clean,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=base_creative,
            policy=pol,
        ),
    )
    record(
        "intentional_fade_control",
        None,
        run_full_qa(
            fade_ctrl,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=fade_creative,
            policy=pol,
        ),
    )
    record(
        "defect_black_frames",
        "tech_black_frames",
        run_full_qa(
            black_bad,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=base_creative,
            policy=pol,
        ),
        base_creative,
    )
    record(
        "defect_frozen_frames",
        "tech_frozen_frames",
        run_full_qa(
            freeze_bad,
            expected_duration_s=4.5,
            clip=Clip(0, int(4.5 * US), 3.0, ["hook:question"], "Static test"),
            srt_path=good_srt,
            creative=build_default_creative(
                int(4.5 * US), framing="fit", caption_preset="clean_minimal"
            ),
            policy=pol,
        ),
    )
    record(
        "defect_clipping_audio",
        "audio_true_peak",
        run_full_qa(
            clip_audio,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=base_creative,
            policy=pol,
        ),
        base_creative,
    )
    record(
        "repaired_clipping_audio",
        None,
        run_full_qa(
            clip_audio_fixed,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=base_creative,
            policy=pol,
        ),
    )
    record(
        "defect_corrupt_file",
        "tech_probe",
        run_full_qa(
            corrupt,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=base_creative,
            policy=pol,
        ),
    )
    record(
        "defect_missing_file",
        "tech_file_exists",
        run_full_qa(
            missing,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=base_creative,
            policy=pol,
        ),
    )
    record(
        "defect_empty_srt",
        "cap_empty",
        run_full_qa(
            clean,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=empty_srt,
            creative=base_creative,
            policy=pol,
        ),
    )
    record(
        "defect_overlap_srt",
        "cap_overlap",
        run_full_qa(
            clean,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=overlap_srt,
            creative=base_creative,
            policy=pol,
        ),
    )
    record(
        "defect_fast_cps_srt",
        "cap_reading_speed",
        run_full_qa(
            clean,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=fast_srt,
            creative=base_creative,
            policy=pol,
        ),
        base_creative,
    )

    # Creative conflict: punch_in on split_vertical
    bad_creative = CreativeTimeline(
        duration_us=3 * US,
        framing="split_vertical",
        caption_preset="bold_kinetic",
        effects=[EffectEvent("punch_in", 0, 1_500_000, 0.5)],
    )
    record(
        "defect_zoom_conflict",
        "cr_zoom_conflict",
        run_full_qa(
            clean,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            creative=bad_creative,
            policy=pol,
        ),
        bad_creative,
    )

    # Visual conflict: wide two-shot in dynamic_crop
    vp_wide = VisionPlan(
        1280,
        720,
        404,
        720,
        "dynamic_crop",
        total_samples=10,
        multi_face_wide_samples=8,
        stability=CropStability(
            mean_pan_px_per_s=45.0,
            max_pan_px_per_s=120.0,
            reversal_count=1,
            subject_retention_ratio=0.95,
        ),
    )
    record(
        "defect_speaker_cropped",
        "vis_speaker_cropped",
        run_full_qa(
            clean,
            expected_duration_s=3.0,
            clip=clip,
            srt_path=good_srt,
            vision_plan=vp_wide,
            creative=base_creative,
            policy=pol,
        ),
        base_creative,
    )

    # Multi-reel duplicate audit
    dup_issues = audit_job_reels(
        [Clip(0, 10 * US, 3.0, [], "a"), Clip(2 * US, 11 * US, 2.8, [], "b")],
        [
            {"qc_report": {"checks": {"width": 1080, "height": 1920}}},
            {"qc_report": {"checks": {"width": 720, "height": 1280}}},
        ],
    )

    # Per-check latency benchmark on clean clip
    timings_ms: dict[str, float] = {}
    for label, fn in (
        (
            "technical_deep",
            lambda: check_technical(clean, 3.0, pol, base_creative, deep_decode=True),
        ),
        (
            "technical_fast",
            lambda: check_technical(clean, 3.0, pol, base_creative, deep_decode=False),
        ),
        ("captions", lambda: check_captions(good_srt, None, pol)),
        ("visual", lambda: check_visual(clean, vp_wide)),
        ("audio", lambda: check_audio(clean, pol)),
        ("creative", lambda: check_creative_consistency(base_creative, None)),
    ):
        t0 = time.monotonic()
        fn()
        timings_ms[label] = round((time.monotonic() - t0) * 1000, 1)

    # Audio repair proof numbers
    before_audio = check_audio(clip_audio, pol).evidence
    after_audio = check_audio(clip_audio_fixed, pol).evidence

    tp = sum(c["tp"] for c in cases)
    fp = sum(c["fp"] for c in cases)
    fn = sum(c["fn"] for c in cases)
    tn = sum(c["tn"] for c in cases)
    precision = round(tp / (tp + fp), 3) if (tp + fp) else 1.0
    recall = round(tp / (tp + fn), 3) if (tp + fn) else 1.0

    report = {
        "schema_version": 1,
        "policy_version": pol.version,
        "fixture_count": len(cases),
        "metrics": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "precision": precision,
            "recall": recall,
            "note": "Synthetic defect-detector accuracy only; NOT real-world editorial quality.",
        },
        "audio_repair_proof": {
            "before": before_audio,
            "after": after_audio,
        },
        "multi_reel_audit_issues": dup_issues,
        "per_check_latency_ms": timings_ms,
        "natural_media_status": "blocked_no_authorized_human_recordings",
        "cases": cases,
    }
    report_path = out_dir / "evaluation_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                k: report[k]
                for k in (
                    "metrics",
                    "audio_repair_proof",
                    "multi_reel_audit_issues",
                    "per_check_latency_ms",
                )
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
