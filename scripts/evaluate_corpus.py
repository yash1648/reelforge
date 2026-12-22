"""Reproducible multi-category evaluation corpus, semantic comparison, and repeated-run benchmarks."""

from __future__ import annotations

import json
import statistics
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from reelforge.core import Transcript
from reelforge.discovery import candidates
from reelforge.pipeline import execute
from reelforge.store import Store

ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = ROOT / "evidence" / "corpus"
PIPER_MODEL = ROOT / "evidence/models/piper/en/en_US/ljspeech/high/en_US-ljspeech-high.onnx"
ASR_MODEL = ROOT / "evidence/models/small.en"


def _draw_face(img: np.ndarray, cx: int, cy: int, r: int = 100) -> None:
    cv2.ellipse(
        img, (cx, cy - int(r * 0.15)), (int(r * 0.82), int(r * 1.05)), 0, 0, 360, (30, 30, 35), -1
    )
    cv2.ellipse(img, (cx, cy), (int(r * 0.75), int(r * 0.95)), 0, 0, 360, (175, 195, 225), -1)
    for dx in (-int(r * 0.3), int(r * 0.3)):
        cv2.ellipse(
            img,
            (cx + dx, cy - int(r * 0.15)),
            (int(r * 0.18), int(r * 0.10)),
            0,
            0,
            360,
            (120, 130, 150),
            -1,
        )
        cv2.circle(img, (cx + dx, cy - int(r * 0.15)), int(r * 0.08), (35, 35, 45), -1)
        cv2.line(
            img,
            (cx + dx - int(r * 0.18), cy - int(r * 0.32)),
            (cx + dx + int(r * 0.18), cy - int(r * 0.32)),
            (40, 40, 45),
            max(2, r // 18),
        )
    cv2.line(
        img, (cx, cy - int(r * 0.1)), (cx, cy + int(r * 0.2)), (140, 155, 180), max(2, r // 15)
    )
    cv2.ellipse(
        img,
        (cx, cy + int(r * 0.22)),
        (int(r * 0.14), int(r * 0.07)),
        0,
        0,
        360,
        (120, 130, 150),
        -1,
    )
    cv2.ellipse(
        img, (cx, cy + int(r * 0.48)), (int(r * 0.26), int(r * 0.09)), 0, 0, 360, (90, 95, 145), -1
    )


def _synth_speech(text: str, wav_path: Path) -> float:
    subprocess.run(
        ["piper", "--model", str(PIPER_MODEL), "--output-file", str(wav_path)],
        input=text,
        text=True,
        check=True,
    )
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(wav_path),
        ],
        text=True,
    )
    return float(out.strip())


def _build_video_from_frames(
    frames: list[np.ndarray], wav_path: Path, out_mp4: Path, fps: int = 10, noisy: bool = False
) -> None:
    raw_avi = out_mp4.with_suffix(".avi")
    h, w = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(raw_avi), cv2.VideoWriter_fourcc(*"MJPG"), fps, (w, h))
    for frame in frames:
        writer.write(frame)
    writer.release()

    if noisy:
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(raw_avi),
            "-i",
            str(wav_path),
            "-f",
            "lavfi",
            "-i",
            "anoisesrc=color=pink:amplitude=0.04:sample_rate=22050",
            "-filter_complex",
            "[1:a][2:a]amix=inputs=2:duration=shortest[a]",
            "-map",
            "0:v",
            "-map",
            "[a]",
            "-shortest",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(out_mp4),
        ]
    else:
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(raw_avi),
            "-i",
            str(wav_path),
            "-shortest",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(out_mp4),
        ]
    subprocess.run(cmd, check=True)
    raw_avi.unlink(missing_ok=True)


def build_corpus() -> list[dict]:
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        {
            "name": "01_talking_head",
            "category": "Single-speaker talking head",
            "preset": "bold_kinetic",
            "framing": "smart",
            "noisy": False,
            "text": (
                "And before we start, let me check the microphone level. "
                "Why do short tutorials work best when they focus on one clear problem? "
                "Because viewers decide within three seconds whether your explanation is worth their time. "
                "Start with the exact outcome, remove unnecessary setup, and show the result clearly. "
                "Why do short tutorials work best when they stay focused on a single problem? "
                "Because viewers decide quickly whether an explanation respects their time. "
                "Finally, how can you verify that your edit actually communicates clearly? "
                "Watch the final export without sound and check that every caption is readable and complete."
            ),
        },
        {
            "name": "02_two_person",
            "category": "Two-person interview (wide two-shot)",
            "preset": "podcast_highlight",
            "framing": "smart",
            "noisy": False,
            "text": (
                "How should a two-person interview be framed for vertical video? "
                "When both speakers sit far apart in a wide shot, cropping blindly cuts one person out. "
                "Instead, preserve the full frame over a subtle background when both speakers matter. "
                "That way, viewers see every reaction and gesture clearly."
            ),
        },
        {
            "name": "03_educational_slides",
            "category": "Educational content (no face)",
            "preset": "clean_minimal",
            "framing": "smart",
            "noisy": False,
            "text": (
                "Here is how frame-accurate video timelines prevent audio drift. "
                "Store every edit boundary in integer microseconds, then quantize cleanly to the output frame grid. "
                "Therefore, video frames and audio samples remain aligned across every rendered clip."
            ),
        },
        {
            "name": "04_multi_scene_moving",
            "category": "Multiple scene changes + moving subject",
            "preset": "bold_kinetic",
            "framing": "face",
            "noisy": False,
            "text": (
                "What happens when a subject moves across the frame and the camera cuts to a new angle? "
                "A smooth tracker follows gradual motion without jitter, while scene boundary detection resets the crop immediately on a hard cut. "
                "This keeps the subject centered without sluggish panning across cuts."
            ),
        },
        {
            "name": "05_noisy_background",
            "category": "Background noise + talking head",
            "preset": "podcast_highlight",
            "framing": "smart",
            "noisy": True,
            "text": (
                "Why does voice activity detection matter when background noise is present? "
                "Noise can confuse naive silence detectors into thinking someone is speaking continuously. "
                "Filtering speech segments accurately keeps clip boundaries tight and clean."
            ),
        },
    ]

    fixtures = []
    for spec in specs:
        name = str(spec["name"])
        mp4 = CORPUS_DIR / f"{name}.mp4"
        wav = CORPUS_DIR / f"{name}.wav"
        dur = _synth_speech(str(spec["text"]), wav)
        fps = 10
        n_frames = max(10, int(round(dur * fps)))
        frames: list[np.ndarray] = []
        for i in range(n_frames):
            img = np.full((720, 1280, 3), (40, 50, 68), dtype=np.uint8)
            if name in {"01_talking_head", "05_noisy_background"}:
                _draw_face(img, 640, 340, 120)
                cv2.putText(img, name, (40, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (220, 220, 230), 2)
            elif name == "02_two_person":
                _draw_face(img, 260, 340, 110)
                _draw_face(img, 1020, 340, 110)
            elif name == "03_educational_slides":
                img[:] = (240, 244, 248)
                cv2.rectangle(img, (80, 80), (1200, 640), (45, 75, 135), 4)
                cv2.putText(
                    img,
                    "TIMELINE IR: INTEGER MICROSECONDS",
                    (140, 220),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.3,
                    (25, 35, 55),
                    3,
                )
                cv2.putText(
                    img,
                    "30fps Rational Quantization + Safe Captions",
                    (140, 340),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.0,
                    (60, 85, 120),
                    2,
                )
            elif name == "04_multi_scene_moving":
                if i < n_frames // 2:
                    cx = int(280 + (720 * i / max(1, n_frames // 2)))
                    _draw_face(img, cx, 350, 115)
                else:
                    img[:] = (185, 168, 150)
                    _draw_face(img, 920, 350, 115)
            frames.append(img)
        _build_video_from_frames(frames, wav, mp4, fps=fps, noisy=bool(spec["noisy"]))
        fixtures.append({**spec, "mp4": str(mp4), "duration_s": round(dur, 3)})
    return fixtures


def run_evaluation(fixtures: list[dict]) -> dict:
    store = Store(CORPUS_DIR / "jobs")
    report: list[dict] = []
    for fx in fixtures:
        cfg = {
            "model": str(ASR_MODEL),
            "device": "auto",
            "minimum": 6.0,
            "maximum": 18.0,
            "count": 2,
            "topic": "",
            "framing": fx["framing"],
            "caption_preset": fx["preset"],
            "ranking_mode": "semantic",
            "encoder": "auto",
            "max_bytes": 4 * 1024**3,
            "max_duration": 7200.0,
            "memory_mb": 6144,
            "asr_timeout": 600.0,
        }
        ident = execute(store, fx["mp4"], cfg, analyze=False)
        job = store.get(ident)
        job_dir = store.path(ident)
        timeline = json.loads((job_dir / "timeline.json").read_text())
        transcript = Transcript.parse(
            json.loads((job_dir / "transcript.json").read_text()), timeline["source_duration"]
        )
        lex_clips = candidates(
            transcript, timeline["source_duration"], minimum=6, maximum=18, count=2, mode="lexical"
        )
        outputs = json.loads((job_dir / "outputs.json").read_text())
        metrics = json.loads((job_dir / "metrics.json").read_text())
        vision = (
            json.loads((job_dir / "clip-01/vision.json").read_text())
            if (job_dir / "clip-01/vision.json").exists()
            else None
        )

        # Extract 3 contact-sheet frames from clip-01
        reel = job_dir / "clip-01/reel.mp4"
        sheet = CORPUS_DIR / f"{fx['name']}_sheet.png"
        if reel.is_file():
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    str(reel),
                    "-vf",
                    "fps=0.5,scale=360:640,tile=3x1",
                    "-frames:v",
                    "1",
                    str(sheet),
                ],
                check=True,
            )

        report.append(
            {
                "name": fx["name"],
                "category": fx["category"],
                "job_id": ident,
                "state": job["state"],
                "wall_seconds": round(metrics["wall_seconds"], 3),
                "semantic_clips": timeline["clips"],
                "lexical_clip_texts": [c.text for c in lex_clips],
                "vision": vision,
                "output_meta": outputs[0]["output"] if outputs else None,
                "encoder": outputs[0]["encoder"] if outputs else None,
                "contact_sheet": str(sheet.relative_to(ROOT)) if sheet.is_file() else None,
            }
        )
    return {"corpus": report}


def run_benchmarks() -> dict:
    """Repeated-run benchmarks (3 runs) for CPU vs CUDA ASR and NVENC vs libx264."""
    bench_store = Store(CORPUS_DIR / "bench_jobs")
    fixture = str(ROOT / "evidence/fixture.mp4")
    results: dict[str, list[dict]] = {"cpu_nvenc": [], "cuda_nvenc": [], "cuda_x264": []}

    for label, device, encoder in [
        ("cpu_nvenc", "cpu", "h264_nvenc"),
        ("cuda_nvenc", "cuda", "h264_nvenc"),
        ("cuda_x264", "cuda", "libx264"),
    ]:
        for run_idx in range(3):
            # Clear ASR cache for run 0 (cold) and keep for runs 1-2 (warm)
            if run_idx == 0:
                for p in (bench_store.root / "cache").glob("*.json"):
                    p.unlink(missing_ok=True)
            cfg = {
                "model": str(ASR_MODEL),
                "device": device,
                "minimum": 8.0,
                "maximum": 18.0,
                "count": 1,
                "topic": "",
                "framing": "smart",
                "caption_preset": "bold_kinetic",
                "ranking_mode": "semantic",
                "encoder": encoder,
                "max_bytes": 4 * 1024**3,
                "max_duration": 7200.0,
                "memory_mb": 6144,
                "asr_timeout": 600.0,
            }
            ident = execute(bench_store, fixture, cfg, analyze=False)
            job_dir = bench_store.path(ident)
            metrics = json.loads((job_dir / "metrics.json").read_text())
            procs = {p["executable"]: p for p in metrics["processes"]}
            results[label].append(
                {
                    "run": run_idx,
                    "cache": "cold" if run_idx == 0 else "warm",
                    "wall_seconds": round(metrics["wall_seconds"], 3),
                    "asr_seconds": round(procs.get("python", {}).get("wall_seconds", 0.0), 3),
                    "asr_rss_mib": round(
                        procs.get("python", {}).get("sampled_peak_rss_bytes", 0) / 1024**2, 1
                    ),
                    "vision_seconds": round(
                        procs.get("reelforge.vision", {}).get("wall_seconds", 0.0), 3
                    ),
                    "render_seconds": round(procs.get("ffmpeg", {}).get("wall_seconds", 0.0), 3),
                    "render_rss_mib": round(
                        procs.get("ffmpeg", {}).get("sampled_peak_rss_bytes", 0) / 1024**2, 1
                    ),
                }
            )

    summary = {}
    for label, runs in results.items():
        summary[label] = {
            "runs": runs,
            "median_render_s": round(statistics.median(r["render_seconds"] for r in runs), 3),
            "median_warm_wall_s": round(
                statistics.median(r["wall_seconds"] for r in runs if r["cache"] == "warm"), 3
            ),
            "cold_asr_s": runs[0]["asr_seconds"],
        }
    return summary


if __name__ == "__main__":
    t0 = time.monotonic()
    fixtures = build_corpus()
    eval_data = run_evaluation(fixtures)
    bench_data = run_benchmarks()
    out = {
        "total_eval_wall_s": round(time.monotonic() - t0, 2),
        **eval_data,
        "benchmarks": bench_data,
    }
    (CORPUS_DIR / "evaluation_report.json").write_text(json.dumps(out, indent=2) + "\n")
    print("Evaluation complete in", out["total_eval_wall_s"], "s")
    print(json.dumps(bench_data, indent=2))
