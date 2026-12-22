"""Phase 7 regression tests: QA engine, hard gates, self-repair, bundles v2, multi-reel audit."""

from __future__ import annotations

import json
import subprocess

from reelforge.bundles import write_job_manifest, write_reel_bundle
from reelforge.core import US, Clip
from reelforge.creative import (
    CreativeTimeline,
    EffectEvent,
    TransitionEvent,
)
from reelforge.pipeline import execute
from reelforge.qa import (
    QualityFinding,
    QualityPolicy,
    RepairAttempt,
    audit_job_reels,
    check_audio,
    check_captions,
    check_creative_consistency,
    check_editorial,
    check_technical,
    check_visual,
    run_full_qa,
)
from reelforge.repair import plan_repairs
from reelforge.store import Store
from reelforge.vision import CropStability, VisionPlan


def _make_video(
    path,
    dur: float = 2.0,
    af: str = "loudnorm=I=-14:TP=-2.0:LRA=7,alimiter=limit=0.79:level=0:attack=5:release=50",
    vf: str | None = None,
):
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=1080x1920:rate=30:duration={dur}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:sample_rate=48000:duration={dur}",
    ]
    if vf:
        cmd.extend(["-vf", vf])
    cmd.extend(
        [
            "-af",
            af,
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
    subprocess.run(cmd, check=True)


def test_quality_report_hard_gates_and_skipped_exclusion(tmp_path):
    pol = QualityPolicy()
    clip = Clip(0, 2 * US, 3.0, ["hook:question", "narrative:complete"], "Why does QA matter?")

    # Missing file triggers critical tech_file_exists -> rejected regardless of other scores
    rep = run_full_qa(tmp_path / "missing.mp4", expected_duration_s=2.0, clip=clip, policy=pol)
    assert rep.classification == "rejected"
    assert rep.category_scores["creative"] is None  # skipped, NOT fabricated 100
    assert rep.evidence_coverage < 1.0

    # With repair history, critical becomes repair_failed
    rep2 = run_full_qa(
        tmp_path / "missing.mp4",
        expected_duration_s=2.0,
        clip=clip,
        policy=pol,
        repair_history=[RepairAttempt(attempt=1, actions=[])],
    )
    assert rep2.classification == "repair_failed"


def test_technical_black_vs_intentional_fade(tmp_path):
    pol = QualityPolicy()
    fade_mp4 = tmp_path / "fade.mp4"
    _make_video(fade_mp4, dur=3.0, vf="fade=t=in:st=0:d=0.45,fade=t=out:st=2.55:d=0.45")
    fade_ct = CreativeTimeline(
        duration_us=3 * US,
        framing="fit",
        caption_preset="clean_minimal",
        transition_in=TransitionEvent("fade_black", 450_000),
        transition_out=TransitionEvent("fade_black", 450_000),
    )
    chk_fade = check_technical(fade_mp4, 3.0, pol, fade_ct, deep_decode=True)
    assert chk_fade.status == "passed"

    black_mp4 = tmp_path / "black.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=1080x1920:r=30:d=3.0",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=3.0",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(black_mp4),
        ],
        check=True,
    )
    chk_black = check_technical(black_mp4, 3.0, pol, None, deep_decode=True)
    assert chk_black.status == "failed"
    assert any(f.check_id == "tech_black_frames" for f in chk_black.findings)


def test_caption_checks_all_defects(tmp_path):
    pol = QualityPolicy()
    assert any(f.check_id == "cap_missing" for f in check_captions(None, None, pol).findings)

    empty = tmp_path / "empty.srt"
    empty.write_text("", encoding="utf-8")
    assert any(f.check_id == "cap_empty" for f in check_captions(empty, None, pol).findings)

    bad_ts = tmp_path / "bad_ts.srt"
    bad_ts.write_text("1\n00:XX:00,000 --> 00:00:01,000\nOops\n", encoding="utf-8")
    assert any(
        f.check_id == "cap_bad_timestamp" for f in check_captions(bad_ts, None, pol).findings
    )

    ov = tmp_path / "ov.srt"
    ov.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nOne\n\n2\n00:00:01,000 --> 00:00:02,500\nTwo\n",
        encoding="utf-8",
    )
    assert any(f.check_id == "cap_overlap" for f in check_captions(ov, None, pol).findings)

    fast = tmp_path / "fast.srt"
    fast.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nA" * 1
        + " "
        + "supercalifragilisticexpialidocious" * 2
        + "\n",
        encoding="utf-8",
    )
    assert any(f.check_id == "cap_reading_speed" for f in check_captions(fast, None, pol).findings)

    ass = tmp_path / "bad.ass"
    ass.write_text("PlayResX: 640\nPlayResY: 480\n", encoding="utf-8")
    good = tmp_path / "good.srt"
    good.write_text("1\n00:00:00,000 --> 00:00:01,500\nHello world\n", encoding="utf-8")
    assert any(f.check_id == "cap_safe_canvas" for f in check_captions(good, ass, pol).findings)


def test_audio_limiter_level0_prevents_true_peak_overshoot(tmp_path):
    pol = QualityPolicy(target_lufs=-14.0, lufs_tolerance=2.5, max_true_peak_dbtp=-1.0)
    fixed = tmp_path / "fixed.mp4"
    _make_video(fixed, dur=2.5)
    chk = check_audio(fixed, pol)
    assert chk.status == "passed"
    assert chk.evidence["true_peak_dbtp"] <= -1.0

    hot = tmp_path / "hot.mp4"
    _make_video(hot, dur=2.0, af="volume=20dB")
    chk_hot = check_audio(hot, pol)
    assert chk_hot.status == "failed"
    assert any(f.check_id == "audio_true_peak" for f in chk_hot.findings)


def test_visual_editorial_creative_checks_and_plan_repairs(tmp_path):
    vid = tmp_path / "ok.mp4"
    _make_video(vid, dur=2.0)
    vp_bad = VisionPlan(
        1280,
        720,
        404,
        720,
        "dynamic_crop",
        total_samples=10,
        multi_face_wide_samples=7,
        stability=CropStability(
            mean_pan_px_per_s=210.0,
            max_pan_px_per_s=500.0,
            reversal_count=6,
            subject_retention_ratio=0.72,
        ),
    )
    vis = check_visual(vid, vp_bad)
    ids = {f.check_id for f in vis.findings}
    assert {"vis_jitter", "vis_fast_pan", "vis_speaker_cropped"} <= ids

    ed = check_editorial(
        Clip(0, 2 * US, 1.0, ["hook:none", "penalty:context_dependent_opening"], "And so...")
    )
    assert ed.score is not None and ed.score < 60.0

    ct_bad = CreativeTimeline(
        duration_us=3 * US,
        framing="split_vertical",
        caption_preset="bold_kinetic",
        effects=[EffectEvent("punch_in", 0, 1_500_000, 0.5)]
        + [EffectEvent("vignette", 0, 3 * US, 0.2)] * 5,
    )
    cr = check_creative_consistency(ct_bad, None)
    assert cr.status == "failed"
    assert {"cr_zoom_conflict", "cr_excess_effects"} <= {f.check_id for f in cr.findings}

    findings = [
        QualityFinding("audio_true_peak", "audio", "error", "failed", "hot", measured=-0.2),
        QualityFinding("vis_speaker_cropped", "visual", "error", "failed", "cropped"),
        QualityFinding("cr_zoom_conflict", "creative", "error", "failed", "conflict"),
        QualityFinding("cap_reading_speed", "caption", "warning", "failed", "fast"),
        QualityFinding("tech_black_frames", "technical", "error", "failed", "black"),
    ]
    repaired, actions = plan_repairs(findings, ct_bad)
    assert {a.action for a in actions} == {
        "lower_true_peak_headroom",
        "switch_to_split_vertical",
        "remove_punch_in",
        "simplify_preset_reduced_motion",
        "replace_fade_with_hard_cut",
    }
    assert repaired.audio.true_peak_dbtp < ct_bad.audio.true_peak_dbtp
    assert repaired.framing == "split_vertical"
    assert not any(e.kind == "punch_in" for e in repaired.effects)
    assert repaired.caption_preset == "clean_minimal" and repaired.reduced_motion is True
    assert repaired.transition_in.kind == "hard_cut"


def test_audit_job_reels_and_bundles_v2(tmp_path):
    clips = [Clip(0, 10 * US, 3.0, [], "first"), Clip(2 * US, 12 * US, 2.8, [], "second")]
    b1 = write_reel_bundle(
        tmp_path,
        reel_index=1,
        clip=clips[0],
        profile_name="podcast",
        title="Test",
        description="Desc",
        director_decisions=None,
        asset_provenance=[],
        qc_report={"passed": True, "checks": {"width": 1080, "height": 1920}},
        quality_report={"classification": "verified", "quality_index": 92.5},
    )
    b2 = write_reel_bundle(
        tmp_path,
        reel_index=2,
        clip=clips[1],
        profile_name="podcast",
        title="Test 2",
        description="Desc 2",
        director_decisions=None,
        asset_provenance=[],
        qc_report={"passed": False, "checks": {"width": 720, "height": 1280}},
        quality_report={"classification": "human_review_required", "quality_index": 58.0},
    )
    assert b1["schema_version"] == 2
    assert b1["publishing_metadata"]["auto_published"] is False
    assert b1["human_review_required"] is False
    assert b2["human_review_required"] is True

    issues = audit_job_reels(clips, [b1, b2])
    assert "reel_overlap:1_2" in issues
    assert any(i.startswith("inconsistent_resolutions:") for i in issues)

    manifest = write_job_manifest(
        tmp_path,
        job_id="b" * 32,
        profile_name="podcast",
        profile_reason="test",
        bundles=[b1, b2],
        job_qa_issues=issues,
    )
    assert manifest["schema_version"] == 2
    assert manifest["job_qa_issues"] == issues
    assert manifest["reels"][0]["classification"] == "verified"
    assert manifest["reels"][1]["quality_index"] == 58.0


def test_pipeline_writes_quality_report_and_manifest_v2(tmp_path):
    media = tmp_path / "src.mp4"
    _make_video(media, dur=4.5)
    store = Store(tmp_path / "jobs")
    tr = tmp_path / "tr.json"
    tr.write_text(
        json.dumps(
            {
                "segments": [
                    {
                        "start": 0,
                        "end": 4 * US,
                        "text": "Why do clean captions matter? Because viewers read fast on mobile screens.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    cfg = {
        "model": "unused",
        "device": "cpu",
        "transcript": str(tr),
        "minimum": 2.0,
        "maximum": 6.0,
        "count": 1,
        "topic": "",
        "framing": "fit",
        "encoder": "libx264",
        "ranking_mode": "lexical",
        "provider": "baseline",
        "director": False,
        "deep_qa": True,
        "caption_preset": "clean_minimal",
        "profile": "auto",
        "max_bytes": 50_000_000,
        "max_duration": 60.0,
        "memory_mb": 2048,
        "asr_timeout": 60.0,
    }
    ident = execute(store, str(media), cfg, analyze=False)
    job = store.get(ident)
    assert job["state"] == "completed", job.get("error")
    jdir = store.path(ident)
    qrep = json.loads((jdir / "clip-01" / "quality_report.json").read_text())
    assert qrep["schema_version"] == 1
    assert qrep["policy_version"] == "qa-policy-v1"
    assert qrep["classification"] in {"verified", "verified_with_warnings", "repair_failed"}
    bundle = json.loads((jdir / "clip-01" / "bundle.json").read_text())
    assert bundle["schema_version"] == 2
    assert bundle["artifacts"]["quality_report"] == "quality_report.json"
    manifest = json.loads((jdir / "manifest.json").read_text())
    assert manifest["schema_version"] == 2
    assert "job_qa_issues" in manifest
