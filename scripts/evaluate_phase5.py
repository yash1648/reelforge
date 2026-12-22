"""Phase 5 preset gallery (all 8 presets), motion GFX + loudness measurement, and benchmark."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from reelforge.audio_dsp import measure_loudness
from reelforge.captions import PRESETS, captions
from reelforge.core import US, Clip, Segment, Transcript, Word
from reelforge.creative import build_default_creative
from reelforge.render import render
from reelforge.vision import analyze_clip_vision

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "evidence" / "phase5"
FIXTURE = ROOT / "evidence" / "fixture.mp4"
TALKING = ROOT / "evidence" / "corpus" / "01_talking_head.mp4"


def render_preset_gallery() -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tr = Transcript(
        [
            Segment(
                0,
                3 * US,
                "Why do bold captions hold attention?",
                [
                    Word(0, 400_000, "Why"),
                    Word(400_000, 700_000, "do"),
                    Word(700_000, 1_200_000, "bold"),
                    Word(1_200_000, 1_900_000, "captions"),
                    Word(1_900_000, 2_300_000, "hold"),
                    Word(2_300_000, 3 * US, "attention?"),
                ],
            )
        ]
    )
    clip = Clip(0, 3 * US, 1.0, [], "Why do bold captions hold attention?")
    plan = analyze_clip_vision(TALKING, clip, "face", sample_fps=4.0)

    tiles: list[np.ndarray] = []
    report: dict[str, dict] = {}
    for preset_name in PRESETS:
        pdir = OUT_DIR / f"preset_{preset_name}"
        pdir.mkdir(parents=True, exist_ok=True)
        creative = build_default_creative(
            clip.end - clip.start,
            framing="dynamic_crop",
            caption_preset=preset_name,
            intensity="dynamic",
            hook_title="STOP SCROLLING",
        )
        captions(
            tr,
            clip,
            pdir,
            preset_name=preset_name,
            emphasis_words=["captions", "attention"],
            text_layers=creative.text_layers,
        )
        res = render(
            TALKING,
            clip,
            pdir,
            "face",
            "h264_nvenc",
            vision_plan=plan,
            creative=creative,
        )
        frame_png = pdir / "mid.png"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-ss",
                "1.35",
                "-i",
                str(pdir / "reel.mp4"),
                "-frames:v",
                "1",
                str(frame_png),
            ],
            check=True,
        )
        img = cv2.imread(str(frame_png))
        if img is not None:
            thumb = cv2.resize(img, (270, 480))
            cv2.putText(
                thumb, preset_name, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2
            )
            tiles.append(thumb)
        report[preset_name] = {
            "encoder": res["encoder"],
            "anim_style": PRESETS[preset_name].anim_style,
            "border_style": PRESETS[preset_name].border_style,
            "size_bytes": (pdir / "reel.mp4").stat().st_size,
        }

    # Combine 4x2 preset gallery
    row1 = np.hstack(tiles[:4])
    row2 = np.hstack(tiles[4:8])
    gallery = np.vstack([row1, row2])
    cv2.imwrite(str(OUT_DIR / "preset_gallery.png"), gallery)
    return report


def bench_creative_vs_baseline() -> dict:
    """Measure rendering time, size, and BEFORE/AFTER EBU R128 loudness on 11.467s clip."""
    clip = Clip(19_833_333, 31_300_000, 1.0, [], "Why do captions help so much?")
    tr = Transcript(
        [
            Segment(
                clip.start,
                clip.start + 3 * US,
                "Why do captions help so much?",
                [
                    Word(clip.start, clip.start + 500_000, "Why"),
                    Word(clip.start + 500_000, clip.start + 900_000, "do"),
                    Word(clip.start + 900_000, clip.start + 1_600_000, "captions"),
                    Word(clip.start + 1_600_000, clip.start + 2_200_000, "help"),
                    Word(clip.start + 2_200_000, clip.start + 3 * US, "so much?"),
                ],
            )
        ]
    )
    source_loud = measure_loudness(FIXTURE)
    results: dict[str, dict] = {"source_loudness": source_loud.__dict__}

    for label, intensity in (("minimal_baseline", "minimal"), ("dynamic_creative", "dynamic")):
        ldir = OUT_DIR / f"bench_{label}"
        ldir.mkdir(parents=True, exist_ok=True)
        creative = build_default_creative(
            clip.end - clip.start,
            framing="fit",
            caption_preset="creator_punch" if intensity == "dynamic" else "clean_minimal",
            intensity=intensity,
            hook_title="CAPTION TIP" if intensity == "dynamic" else "",
        )
        captions(
            tr,
            clip,
            ldir,
            preset_name=creative.caption_preset,
            text_layers=creative.text_layers,
        )
        t0 = time.monotonic()
        res = render(
            FIXTURE,
            clip,
            ldir,
            "fit",
            "h264_nvenc",
            creative=creative,
            verify_loudness=True,
        )
        dt = time.monotonic() - t0
        results[label] = {
            "wall_seconds": round(dt, 3),
            "encoder": res["encoder"],
            "size_bytes": (ldir / "reel.mp4").stat().st_size,
            "loudness": res.get("loudness"),
        }
    return results


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = {
        "presets": render_preset_gallery(),
        "creative_benchmark": bench_creative_vs_baseline(),
    }
    (OUT_DIR / "evaluation_report.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
