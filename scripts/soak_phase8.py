"""Phase 8 after-optimization verification & honest controlled soak test."""

from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from reelforge.asr import transcribe  # noqa: E402
from reelforge.cache_mgr import inspect_caches, prune_caches  # noqa: E402
from reelforge.core import US, Clip  # noqa: E402
from reelforge.multimodal import (  # noqa: E402
    extract_audio_features,
    extract_audio_features_from_wav,
    load_pcm16_mono,
)
from reelforge.render import render  # noqa: E402
from reelforge.scheduler import probe_gpu, verify_vram_released  # noqa: E402

CORPUS_MP4 = ROOT / "evidence" / "corpus" / "01_talking_head.mp4"
CORPUS_WAV = ROOT / "evidence" / "corpus" / "01_talking_head.wav"
MODEL_DIR = ROOT / "evidence" / "models" / "small.en"


def main() -> None:
    out_dir = ROOT / "evidence" / "phase8"
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = psutil.Process(os.getpid())

    # 1. Measure optimized reelforge.asr.transcribe (int8_float16 CUDA default)
    with tempfile.TemporaryDirectory() as atd:
        wav16 = Path(atd) / "audio16k.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(CORPUS_WAV),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(wav16),
            ],
            check=True,
        )
        t_asr = time.monotonic()
        asr_res = transcribe(str(wav16), str(MODEL_DIR), "cuda")
        asr_wall = round(time.monotonic() - t_asr, 3)
    asr_summary = {
        "engine": asr_res["engine"],
        "compute_type": asr_res.get("compute_type"),
        "cpu_threads": asr_res.get("cpu_threads"),
        "wall_s": asr_wall,
        "segments": len(asr_res["segments"]),
        "word_count": sum(len(s["text"].split()) for s in asr_res["segments"]),
        "warnings": asr_res["warnings"],
    }
    print("Optimized ASR:", asr_summary)

    # 2. Measure optimized render.render (NVDEC + h264_nvenc) with empty ASS
    with tempfile.TemporaryDirectory() as td:
        rdir = Path(td)
        (rdir / "captions.ass").write_text(
            "[Script Info]\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
            "Style: Default,DejaVu Sans,48,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,2,60,60,180,1\n\n[Events]\n"
            "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n",
            encoding="utf-8",
        )
        t_ren = time.monotonic()
        rinfo = render(
            CORPUS_MP4,
            Clip(0, 10 * US, 1.0, [], "bench"),
            rdir,
            "fit",
            "h264_nvenc",
        )
        ren_wall = round(time.monotonic() - t_ren, 3)
        render_summary = {
            "encoder": rinfo["encoder"],
            "failed_encoders": rinfo["failed_encoders"],
            "wall_s": ren_wall,
            "size_kb": round((rdir / "reel.mp4").stat().st_size / 1024, 1),
        }
        print("Optimized Render:", render_summary)

    # 3. Verify windowed audio features match full-file load identically
    full_samples, sr = load_pcm16_mono(CORPUS_WAV)
    af_full = extract_audio_features(full_samples, sr, 5 * US, 15 * US)
    af_win = extract_audio_features_from_wav(CORPUS_WAV, 5 * US, 15 * US)
    audio_equiv = af_full == af_win
    del full_samples

    # 4. Controlled short soak test (20 iterations: windowed audio + cache inspect/prune + GPU probe)
    t_soak = time.monotonic()
    rss_start = proc.memory_info().rss / (1024 * 1024)
    fds_start = proc.num_fds()
    gpu_start = probe_gpu()
    rss_samples: list[float] = []
    with tempfile.TemporaryDirectory() as td:
        croot = Path(td)
        (croot / "cache").mkdir()
        (croot / "jobs").mkdir()
        (croot / "jobs" / "active.txt").write_text("keep")
        for i in range(20):
            _ = extract_audio_features_from_wav(CORPUS_WAV, (i % 20) * US, ((i % 20) + 5) * US)
            f = croot / "cache" / f"item_{i:02d}.json"
            f.write_text("x" * 4096)
            _ = inspect_caches(croot)
            _ = prune_caches(croot, max_total_bytes=20_000)
            rss_samples.append(round(proc.memory_info().rss / (1024 * 1024), 1))
        active_intact = (croot / "jobs" / "active.txt").is_file()
    soak_duration_s = round(time.monotonic() - t_soak, 3)
    rss_end = proc.memory_info().rss / (1024 * 1024)
    fds_end = proc.num_fds()
    child_count = len(proc.children(recursive=True))
    vram_ok, vram_end = verify_vram_released(max(gpu_start.used_mib + 100, 300), wait_s=2.0)

    report = {
        "schema_version": 1,
        "optimized_asr": asr_summary,
        "optimized_render": render_summary,
        "audio_window_equivalence": audio_equiv,
        "soak": {
            "completed_iterations": 20,
            "completed_duration_s": soak_duration_s,
            "rss_start_mb": round(rss_start, 1),
            "rss_end_mb": round(rss_end, 1),
            "rss_growth_mb": round(rss_end - rss_start, 1),
            "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1),
            "fds_start": fds_start,
            "fds_end": fds_end,
            "orphan_children": child_count,
            "vram_start_mib": gpu_start.used_mib,
            "vram_end_mib": vram_end,
            "vram_released": vram_ok,
            "active_job_protected": active_intact,
            "note": (
                "Short controlled in-process soak test (NOT a 60-minute endurance run). "
                "60-minute sustained endurance remains unrun in this session."
            ),
        },
    }
    (out_dir / "after_and_soak.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
