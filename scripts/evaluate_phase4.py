"""Phase 4 benchmark: fast blur vs full-res blur + render all 7 adaptive layouts + debug sheet."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from reelforge.captions import captions
from reelforge.core import US, Clip, Segment, Transcript, Word
from reelforge.render import render
from reelforge.vision import analyze_clip_vision, render_tracking_debug

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "evidence" / "phase4"
FIXTURE = ROOT / "evidence" / "fixture.mp4"
TWO_PERSON = ROOT / "evidence" / "corpus" / "02_two_person.mp4"
SLIDES = ROOT / "evidence" / "corpus" / "03_educational_slides.mp4"
MOVING = ROOT / "evidence" / "corpus" / "04_multi_scene_moving.mp4"


def bench_blur_optimization() -> dict:
    """Compare old full-res boxblur=30:3 vs new 270x480 boxblur=8:2 on identical 11.5s clip."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    old_f = (
        "[0:v]split[bg][fg];[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=30:3[blur];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[front];"
        "[blur][front]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[out]"
    )
    new_f = (
        "[0:v]split[bg][fg];"
        "[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        "boxblur=8:2,scale=1080:1920:flags=bilinear[blur];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[front];"
        "[blur][front]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[out]"
    )
    results = {}
    for encoder in ("h264_nvenc", "libx264"):
        enc_opts = (
            ["-preset", "p5", "-cq", "18", "-b:v", "0"]
            if encoder == "h264_nvenc"
            else ["-preset", "medium", "-crf", "18"]
        )
        for label, filt in (("old_fullres_blur", old_f), ("new_fast_blur", new_f)):
            out_mp4 = OUT_DIR / f"bench_{encoder}_{label}.mp4"
            t0 = time.monotonic()
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-ss",
                    "19.833",
                    "-i",
                    str(FIXTURE),
                    "-t",
                    "11.467",
                    "-filter_complex",
                    filt,
                    "-map",
                    "[out]",
                    "-map",
                    "0:a:0",
                    "-c:v",
                    encoder,
                    *enc_opts,
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(out_mp4),
                ],
                check=True,
            )
            dt = time.monotonic() - t0
            results[f"{encoder}_{label}"] = {
                "wall_seconds": round(dt, 3),
                "size_bytes": out_mp4.stat().st_size,
            }
    return results


def render_all_layouts() -> dict:
    """Render actual MP4 + contact sheet for adaptive layouts & tracking debug overlay."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tr = Transcript(
        [
            Segment(
                0,
                3 * US,
                "Adaptive vertical cinematography.",
                [
                    Word(0, 900_000, "Adaptive"),
                    Word(900_000, 1_800_000, "vertical"),
                    Word(1_800_000, 3 * US, "cinematography."),
                ],
            )
        ]
    )
    clip = Clip(0, 3 * US, 1.0, [], "Adaptive vertical cinematography.")
    specs = [
        ("fit", SLIDES),
        ("center", FIXTURE),
        ("dynamic_crop", MOVING),
        ("split_vertical", TWO_PERSON),
        ("pip", TWO_PERSON),
        ("group", TWO_PERSON),
        ("content_focus", SLIDES),
    ]
    report = {}
    for layout, src in specs:
        ldir = OUT_DIR / f"layout_{layout}"
        ldir.mkdir(parents=True, exist_ok=True)
        mode = "face" if layout == "dynamic_crop" else layout
        plan = analyze_clip_vision(src, clip, mode, sample_fps=4.0)
        captions(tr, clip, ldir, preset_name="podcast_highlight")
        res = render(src, clip, ldir, mode, "h264_nvenc", vision_plan=plan)
        sheet = OUT_DIR / f"layout_{layout}_sheet.png"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(ldir / "reel.mp4"),
                "-vf",
                "fps=1,scale=270:480,tile=3x1",
                "-frames:v",
                "1",
                str(sheet),
            ],
            check=True,
        )
        if layout == "dynamic_crop":
            render_tracking_debug(src, clip, plan, OUT_DIR / "tracking_debug.png")
        report[layout] = {
            "effective_layout": plan.layout,
            "encoder": res["encoder"],
            "width": res["output"]["video"]["width"],
            "height": res["output"]["video"]["height"],
            "tracks": plan.tracks_observed,
            "detector": plan.detector_backend,
            "saliency": plan.content_saliency,
            "stability": plan.stability.__dict__ if plan.stability else None,
            "sheet": str(sheet.relative_to(ROOT)),
        }
    return report


if __name__ == "__main__":
    out = {
        "blur_benchmark": bench_blur_optimization(),
        "layouts": render_all_layouts(),
    }
    (OUT_DIR / "evaluation_report.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
