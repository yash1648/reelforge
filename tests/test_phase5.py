import subprocess
from pathlib import Path

import pytest

from reelforge.assets import AssetLibrary
from reelforge.audio_dsp import build_audio_filter, measure_loudness
from reelforge.captions import PRESETS, captions
from reelforge.core import US, Clip, ForgeError, Segment, Transcript, Word
from reelforge.creative import (
    AudioTreatment,
    CreativeTimeline,
    EffectEvent,
    TextLayer,
    TransformKeyframe,
    build_default_creative,
    ease,
)
from reelforge.models_mgr import discover_models, remove_local_model, verify_model_integrity


def test_creative_timeline_validation_and_easing():
    assert ease("linear", 0.5) == 0.5
    assert 0.8 < ease("ease_out", 0.5) < 1.0
    assert ease("ease_in_out", 0.0) == 0.0
    assert ease("ease_in_out", 1.0) == 1.0
    assert ease("back_out", 1.0) == pytest.approx(1.0)

    ct = build_default_creative(
        5 * US,
        framing="smart",
        caption_preset="creator_punch",
        intensity="dynamic",
        hook_title="Key Insight",
    )
    ct.validate()
    assert len(ct.text_layers) == 1
    assert len(ct.graphic_layers) == 1
    assert len(ct.effects) == 1

    # Non-finite keyframe rejected
    with pytest.raises(ForgeError, match="Non-finite"):
        TransformKeyframe(0, x=float("nan")).validate(5 * US)

    # Unsafe FFmpeg/shell syntax rejected in TextLayer
    with pytest.raises(ForgeError, match="Unsafe"):
        TextLayer("hook_title", "$(rm -rf /)", 0, US).validate(5 * US)

    # Out-of-bounds effect rejected
    with pytest.raises(ForgeError, match="exceed clip duration"):
        EffectEvent("vignette", 0, 10 * US).validate(5 * US)

    # Excessive layers rejected
    with pytest.raises(ForgeError, match="maximum creative layers"):
        CreativeTimeline(
            5 * US,
            text_layers=[TextLayer("callout", "ok", 0, US) for _ in range(17)],
        ).validate()


def test_all_eight_caption_presets_and_reduced_motion(tmp_path):
    assert len(PRESETS) == 8
    tr = Transcript(
        [
            Segment(
                0,
                2 * US,
                "Creative kinetic captions.",
                [
                    Word(0, 600_000, "Creative"),
                    Word(600_000, 1_300_000, "kinetic"),
                    Word(1_300_000, 2 * US, "captions."),
                ],
            )
        ]
    )
    clip = Clip(0, 2 * US, 1.0, [], "")
    tl = [TextLayer("hook_title", "HOOK", 0, 1_500_000)]

    for name in PRESETS:
        sub = tmp_path / name
        sub.mkdir()
        captions(tr, clip, sub, preset_name=name, text_layers=tl)
        ass = (sub / "captions.ass").read_text()
        assert "MotionTitle" in ass
        assert "HOOK" in ass

    # Reduced motion strips pop/bounce/slide/fade tags
    rm_dir = tmp_path / "reduced"
    rm_dir.mkdir()
    captions(tr, clip, rm_dir, preset_name="creator_punch", reduced_motion=True, text_layers=tl)
    rm_ass = (rm_dir / "captions.ass").read_text()
    assert r"\fscx114" not in rm_ass
    assert r"\fad(" not in rm_ass


def test_audio_dsp_filter_and_loudness_measurement(tmp_path):
    filt = build_audio_filter(AudioTreatment(target_lufs=-14.0, denoise=True), 5.0)
    assert "loudnorm=I=-14.0" in filt
    assert "afftdn" in filt
    assert "acompressor" in filt

    wav = tmp_path / "tone.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "2",
            "-af",
            "volume=-20dB",
            str(wav),
        ],
        check=True,
    )
    lr = measure_loudness(wav, target_lufs=-14.0)
    # FFmpeg sine defaults to -18 dBFS; -20dB attenuation yields ~ -41.75 LUFS / -38 dBTP.
    assert -50.0 < lr.integrated_lufs < -30.0
    assert lr.compliant is False


def test_asset_library_registration_search_and_security(tmp_path):
    lib = AssetLibrary(tmp_path)
    img = tmp_path / "logo.png"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=64x64",
            "-frames:v",
            "1",
            str(img),
        ],
        check=True,
    )
    rec = lib.register(str(img), kind="image", license_name="CC0", tags=["logo", "brand"])
    assert rec.sha256 and rec.license == "CC0"
    found = lib.search("brand")
    assert len(found) == 1 and found[0].asset_id == rec.asset_id

    _, resolved = lib.resolve(rec.asset_id)
    assert resolved.is_file()

    # Traversal rejected
    with pytest.raises(ForgeError, match="Invalid asset_id"):
        lib.resolve("../etc/passwd")

    # Missing license rejected
    with pytest.raises(ForgeError, match="license metadata"):
        lib.register(str(img), kind="image", license_name="")


def test_model_manager_verify_and_safe_remove(tmp_path):
    mroot = tmp_path / "models"
    mroot.mkdir()
    mdir = mroot / "dummy-model"
    mdir.mkdir()
    mfile = mdir / "weights.bin"
    mfile.write_bytes(b"hello-weights")

    info = verify_model_integrity(mfile)
    assert info["size_bytes"] == len(b"hello-weights")
    verify_model_integrity(mfile, expected_sha256=info["sha256"])

    with pytest.raises(ForgeError, match="checksum mismatch"):
        verify_model_integrity(mfile, expected_sha256="0" * 64)

    with pytest.raises(ForgeError, match="Invalid model name"):
        remove_local_model(mroot, "../escape")

    assert remove_local_model(mroot, "dummy-model") is True
    assert not mdir.exists()

    statuses = discover_models(Path("evidence/models"))
    by_name = {s.name: s for s in statuses}
    assert by_name["haar"].weights_installed is True
    assert by_name["talknet"].inference_verified is False
