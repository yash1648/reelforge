import json
import subprocess

import cv2
import numpy as np
import pytest

from reelforge.asd import load_asd_backend, smooth_speaker_timeline
from reelforge.core import US, Clip, ForgeError
from reelforge.director import DirectedClip, DirectorPlan, enforce_visual_constraints
from reelforge.pipeline import execute
from reelforge.render import build_layout_filter
from reelforge.store import Store
from reelforge.vision import (
    CropKeyframe,
    FaceDetection,
    KalmanBoxTrack,
    VisionPlan,
    analyze_clip_vision,
    estimate_content_saliency,
    render_tracking_debug,
)


def test_kalman_track_prediction_and_update():
    tr = KalmanBoxTrack(1, 100.0, 100.0, 80.0, 80.0, last_seen_s=0.0)
    tr.update(FaceDetection(140, 100, 80, 80, 0.9), 0.25)
    assert tr.hits == 2
    assert tr.vx > 0.0
    prev_x = tr.x
    tr.predict(0.25)
    assert tr.x > prev_x


def test_asd_smoothing_offscreen_overlap_and_gating(tmp_path):
    # Off-screen speech & silence
    res_off = smooth_speaker_timeline(
        [
            (0.0, {}, 0.05),  # Audio active, no visible track -> off_screen
            (0.2, {}, 0.002),  # Silent -> not_speaking
        ]
    )
    assert res_off.verified_speaker_identity is False
    assert res_off.samples[0].state == "off_screen"
    assert res_off.samples[1].state == "not_speaking"

    # Overlapping speakers
    res_ov = smooth_speaker_timeline([(0.0, {1: 0.85, 2: 0.80}, 0.05)])
    assert res_ov.samples[0].state == "overlapping"
    assert res_ov.overlap_ratio == 1.0

    # Hysteresis resists 1-frame speaker flip
    res_hys = smooth_speaker_timeline(
        [
            (0.0, {1: 0.9, 2: 0.1}, 0.05),
            (0.2, {1: 0.85, 2: 0.15}, 0.05),
            (0.4, {1: 0.3, 2: 0.95}, 0.05),
        ],
        ema_alpha=0.8,
        min_hold_samples=3,
    )
    assert res_hys.dominant_track_id == 1

    # Missing TalkNet/LR-ASD weights fail explicitly
    with pytest.raises(ForgeError, match="requires verified local weights"):
        load_asd_backend("talknet", tmp_path / "missing.onnx")
    assert load_asd_backend("proxy") == "proxy_lip_rms"


def test_saliency_and_director_visual_constraints():
    blank = np.full((180, 320), 240, dtype=np.uint8)
    sal_blank, _ = estimate_content_saliency(blank)

    slide = np.full((180, 320), 245, dtype=np.uint8)
    for y in range(25, 160, 18):
        cv2.line(slide, (20, y), (300, y), 20, 2)
    sal_slide, _ = estimate_content_saliency(slide)
    assert sal_slide > sal_blank + 0.3

    # Wide two-shot overrides single crop -> split_vertical and disables zoom
    vp_two = VisionPlan(
        1280,
        720,
        404,
        720,
        "fit",
        total_samples=20,
        multi_face_wide_samples=18,
    )
    plan = DirectorPlan(
        version=1,
        provider="mock",
        model="m",
        cached=False,
        clips=[
            DirectedClip(
                candidate_id=0,
                start_us=0,
                end_us=5 * US,
                evidence_segment_indices=[0],
                caption_preset="bold_kinetic",
                emphasis_words=[],
                framing="dynamic_crop",
                dynamic_zoom="subtle_in",
                trim_leading_silence_us=0,
                pace="normal",
                title="",
                description="",
                rationale="ok",
                requested_framing="dynamic_crop",
            )
        ],
    )
    constrained = enforce_visual_constraints(plan, [vp_two])
    assert constrained.clips[0].framing == "split_vertical"
    assert constrained.clips[0].dynamic_zoom == "none"
    assert "split_vertical" in constrained.clips[0].override_reason

    # High-saliency no-face slide overrides crop -> fit
    vp_slide = VisionPlan(
        1280,
        720,
        404,
        720,
        "fit",
        total_samples=20,
        no_face_samples=20,
        content_saliency=0.8,
    )
    constrained_s = enforce_visual_constraints(plan, [vp_slide])
    assert constrained_s.clips[0].framing == "fit"
    assert "slide" in constrained_s.clips[0].override_reason


def test_layout_filters_and_detector_fallback(tmp_path):
    vp = VisionPlan(
        1280,
        720,
        404,
        720,
        "fit",
        keyframes=[CropKeyframe(0.0, 200, "dynamic_crop")],
        split_centers=(300, 980),
        pip_face_center=(640, 340),
    )
    for layout in (
        "fit",
        "center",
        "dynamic_crop",
        "split_vertical",
        "pip",
        "group",
        "content_focus",
    ):
        vp_l = VisionPlan(**{**vp.__dict__, "layout": layout})
        filt = build_layout_filter(layout, tmp_path, vp_l, 3.0)
        assert "ass=captions.ass[out]" in filt

    # Corrupt/missing YuNet model falls back cleanly to Haar
    src = tmp_path / "tiny.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "1.5",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
    )
    bad_model = tmp_path / "corrupt.onnx"
    bad_model.write_bytes(b"not-an-onnx-model")
    plan = analyze_clip_vision(
        src, Clip(0, 1500000, 1.0, [], ""), "face", detector="yunet", face_model=bad_model
    )
    assert plan.detector_backend == "haar"
    dbg = tmp_path / "dbg.png"
    render_tracking_debug(src, Clip(0, 1500000, 1.0, [], ""), plan, dbg)
    assert dbg.is_file()


def test_cached_transcript_still_extracts_audio_features(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=s=640x360:r=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=300:sample_rate=48000",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
    )
    tr = tmp_path / "tr.json"
    tr.write_text(
        json.dumps({"segments": [{"start": 0, "end": 1800000, "text": "Why does audio matter?"}]})
    )
    store = Store(tmp_path / "jobs")
    cfg = {
        "model": "unused",
        "device": "cpu",
        "transcript": str(tr),
        "minimum": 1.0,
        "maximum": 2.0,
        "count": 1,
        "topic": "",
        "framing": "fit",
        "caption_preset": "clean_minimal",
        "ranking_mode": "semantic",
        "encoder": "libx264",
        "max_bytes": 50_000_000,
        "max_duration": 60.0,
        "memory_mb": 2048,
        "asr_timeout": 60.0,
    }
    jid = execute(store, str(src), cfg, analyze=False)
    assert store.get(jid)["state"] == "completed"
    mm = json.loads((store.path(jid) / "clip-01/multimodal.json").read_text())
    assert mm["audio"] is not None
    assert mm["audio"]["rms_energy"] > 0.0
