"""Phase 6 verification: B-roll/music/SFX/xfade rendering proofs + A/B/C/D live Ollama multi-reel eval."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from reelforge.captions import captions
from reelforge.core import US, Clip, Segment, Transcript, Word
from reelforge.creative import build_default_creative
from reelforge.pipeline import execute
from reelforge.qc import post_render_qc
from reelforge.render import render, render_multiclip_xfade
from reelforge.store import Store

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "evidence" / "phase6"
TALKING = ROOT / "evidence" / "corpus" / "01_talking_head.mp4"
ASR_MODEL = ROOT / "evidence" / "models" / "small.en"


def prove_closed_rendering_gaps() -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Generate local authorized synthetic assets (image badge, B-roll video, music bed, SFX chime)
    img_path = OUT_DIR / "badge.png"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=#1E40AF:s=320x180",
            "-frames:v",
            "1",
            str(img_path),
        ],
        check=True,
    )
    music_path = OUT_DIR / "music_bed.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000",
            "-t",
            "5",
            "-af",
            "volume=-12dB",
            str(music_path),
        ],
        check=True,
    )
    sfx_path = OUT_DIR / "chime.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880:sample_rate=48000",
            "-t",
            "0.25",
            "-af",
            "afade=t=out:st=0.05:d=0.20,volume=-10dB",
            str(sfx_path),
        ],
        check=True,
    )

    tr = Transcript(
        [
            Segment(
                0,
                3 * US,
                "Full autonomous mix test.",
                [
                    Word(0, 700_000, "Full"),
                    Word(700_000, 1_500_000, "autonomous"),
                    Word(1_500_000, 2_200_000, "mix"),
                    Word(2_200_000, 3 * US, "test."),
                ],
            )
        ]
    )
    clip = Clip(0, 3 * US, 1.0, [], "Full autonomous mix test.")
    dir_mix = OUT_DIR / "mix_proof"
    dir_mix.mkdir(parents=True, exist_ok=True)
    creative = build_default_creative(
        3 * US, framing="fit", caption_preset="bold_kinetic", intensity="dynamic", hook_title="DEMO"
    )
    captions(tr, clip, dir_mix, preset_name="bold_kinetic", text_layers=creative.text_layers)
    res_mix = render(
        TALKING,
        clip,
        dir_mix,
        "fit",
        "h264_nvenc",
        creative=creative,
        verify_loudness=True,
        overlay_assets=[(img_path, "image", 0.5, 2.2, 0.85)],
        music_track=(music_path, -16.0),
        sfx_events=[(sfx_path, 0.4, 0.6)],
    )
    qc_mix = post_render_qc(dir_mix / "reel.mp4", expected_duration_s=3.0)

    # Multi-clip xfade proof
    clip_b_dir = OUT_DIR / "clip_b"
    clip_b_dir.mkdir(parents=True, exist_ok=True)
    captions(tr, clip, clip_b_dir, preset_name="tech_neon")
    render(TALKING, clip, clip_b_dir, "center", "h264_nvenc", creative=creative)
    xfade_out = OUT_DIR / "multiclip_xfade.mp4"
    xfade_info = render_multiclip_xfade(
        dir_mix / "reel.mp4",
        clip_b_dir / "reel.mp4",
        xfade_out,
        transition="fade",
        transition_s=0.4,
        encoder="h264_nvenc",
    )

    return {
        "overlay_music_sfx_loudness": res_mix.get("loudness"),
        "overlay_music_sfx_qc": qc_mix.__dict__,
        "xfade": xfade_info,
    }


def run_abcd_evaluation() -> dict:
    store = Store(OUT_DIR / "jobs")
    base = {
        "model": str(ASR_MODEL),
        "device": "auto",
        "minimum": 6.0,
        "maximum": 18.0,
        "count": 2,
        "topic": "",
        "framing": "smart",
        "caption_preset": "bold_kinetic",
        "ranking_mode": "semantic",
        "encoder": "auto",
        "profile": "auto",
        "max_bytes": 4 * 1024**3,
        "max_duration": 7200.0,
        "memory_mb": 6144,
        "asr_timeout": 600.0,
        "fallback_policy": "deterministic",
    }
    runs = {
        "A_det_minimal": {**base, "intensity": "minimal", "director": False},
        "B_det_balanced": {**base, "intensity": "balanced", "director": False},
        "C_llm_balanced": {
            **base,
            "intensity": "balanced",
            "provider": "ollama",
            "provider_model": "qwen2.5:3b",
            "quality": "balanced",
        },
        "D_llm_dynamic": {
            **base,
            "intensity": "dynamic",
            "provider": "ollama",
            "provider_model": "qwen2.5:3b",
            "quality": "maximum",
        },
    }
    out = {}
    for label, cfg in runs.items():
        jid = execute(store, str(TALKING), cfg, analyze=False)
        d = store.path(jid)
        job = store.get(jid)
        met = json.loads((d / "metrics.json").read_text()) if (d / "metrics.json").exists() else {}
        man = (
            json.loads((d / "manifest.json").read_text())
            if (d / "manifest.json").exists()
            else None
        )
        dp = (
            json.loads((d / "director_plan.json").read_text())
            if (d / "director_plan.json").exists()
            else None
        )
        out[label] = {
            "job_id": jid,
            "state": job["state"],
            "wall_seconds": round(met.get("wall_seconds", 0.0), 3),
            "profile": man["profile"] if man else None,
            "reel_count": man["reel_count"] if man else 0,
            "manifest_reels": man["reels"] if man else [],
            "director_inference": dp["inference"] if dp else None,
        }
    return out


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "gap_proofs": prove_closed_rendering_gaps(),
        "abcd_evaluation": run_abcd_evaluation(),
    }
    (OUT_DIR / "evaluation_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
