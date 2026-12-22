import json
import subprocess

import pytest

from reelforge.bundles import write_job_manifest, write_reel_bundle
from reelforge.core import US, Clip, ForgeError, Segment, Transcript
from reelforge.creative import EffectEvent, OverlayLayer, build_default_creative
from reelforge.effects import schedule_effects
from reelforge.profiles import resolve_profile
from reelforge.qc import post_render_qc, pre_render_check
from reelforge.render import render_multiclip_xfade
from reelforge.vision import VisionPlan


def test_content_aware_profiles_classification():
    tr_tut = Transcript(
        [Segment(0, 5 * US, "This Python API tutorial explains the algorithm step by step.")]
    )
    prof, reason = resolve_profile("auto", tr_tut)
    assert prof.name == "tutorial"
    assert reason

    tr_int = Transcript([Segment(0, 5 * US, "Welcome to our conversation today.")])
    vp_wide = VisionPlan(1280, 720, 404, 720, "fit", total_samples=10, multi_face_wide_samples=8)
    prof_i, _ = resolve_profile("auto", tr_int, [vp_wide])
    assert prof_i.name == "interview"

    # Explicit user override
    prof_c, _ = resolve_profile("cinematic", tr_tut)
    assert prof_c.name == "cinematic"

    with pytest.raises(ForgeError, match="Unsupported editing profile"):
        resolve_profile("unknown_profile", tr_tut)


def test_effect_scheduler_budgets_cooldowns_and_overlaps():
    rep = schedule_effects(
        duration_us=10 * US,
        intensity="balanced",
        max_effects=3,
        proposed_effects=[
            EffectEvent("punch_in", 0, 1_500_000, 0.5),
            EffectEvent("punch_in", 2_000_000, 3_500_000, 0.5),  # violates 2s cooldown
            EffectEvent("vignette", 0, 10 * US, 0.3),
        ],
        proposed_overlays=[
            OverlayLayer("broll_1", 1_000_000, 3_000_000),
            OverlayLayer("broll_2", 2_000_000, 4_000_000),  # overlaps broll_1
            OverlayLayer("broll_1", 5_000_000, 6_000_000),
            OverlayLayer("broll_1", 7_000_000, 8_000_000),
            OverlayLayer("broll_1", 8_500_000, 9_500_000),  # exceeds repetition limit
        ],
        proposed_text=[],
        proposed_graphics=[],
    )
    assert len(rep.accepted_effects) == 2
    assert any("cooldown" in r for r in rep.rejected_effects)
    assert len(rep.accepted_overlays) == 2
    assert any("overlap" in r for r in rep.rejected_overlays)
    assert any("repetition_limit" in r for r in rep.rejected_overlays)


def test_pre_post_qc_and_xfade_and_bundles(tmp_path):
    ct = build_default_creative(3 * US, framing="fit", caption_preset="bold_kinetic")
    assert pre_render_check(ct, 3.0) == []

    # Generate two tiny 1080x1920 clips and test xfade + acrossfade + QC
    clip_a = tmp_path / "a.mp4"
    clip_b = tmp_path / "b.mp4"
    for p, color in ((clip_a, "blue"), (clip_b, "green")):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=1080x1920:r=30",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000",
                "-t",
                "1.5",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(p),
            ],
            check=True,
        )
    joined = tmp_path / "joined.mp4"
    xf = render_multiclip_xfade(clip_a, clip_b, joined, transition="fade", transition_s=0.4)
    assert abs(xf["actual_duration_s"] - 2.6) < 0.15

    qc = post_render_qc(joined, expected_duration_s=2.6, check_black_freeze=False)
    assert qc.checks["width"] == 1080 and qc.checks["height"] == 1920

    # Bundles & manifest
    bdir = tmp_path / "clip-01"
    bdir.mkdir()
    bundle = write_reel_bundle(
        bdir,
        reel_index=1,
        clip=Clip(0, 2_600_000, 4.2, ["hook:question"], "Why do captions matter so much?"),
        profile_name="educational",
        title="",
        description="",
        director_decisions=None,
        asset_provenance=[],
        qc_report=qc.__dict__,
    )
    assert bundle["publishing_metadata"]["auto_published"] is False
    assert "#captions" in bundle["publishing_metadata"]["hashtags"]
    manifest = write_job_manifest(
        tmp_path,
        job_id="a" * 32,
        profile_name="educational",
        profile_reason="test",
        bundles=[bundle],
    )
    assert manifest["reel_count"] == 1
    assert json.loads((tmp_path / "manifest.json").read_text())["profile"] == "educational"
