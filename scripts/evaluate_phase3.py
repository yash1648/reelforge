"""Phase 3 live Ollama verification, long-form scalability benchmark, and comparison report."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from reelforge.core import US, Segment, Transcript
from reelforge.discovery import candidates
from reelforge.pipeline import execute
from reelforge.scheduler import probe_gpu
from reelforge.store import Store

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "evidence" / "phase3"
ASR_MODEL = ROOT / "evidence/models/small.en"
SOURCE_VIDEO = ROOT / "evidence/corpus/01_talking_head.mp4"


def bench_long_form_podcast() -> dict:
    """Benchmark hierarchical selection on a 60-minute (600-sentence) multi-topic transcript."""
    topics = [
        "Why do audio levels ruin beginner podcasts? Most people record far from the microphone, so room echo destroys clarity. Place the mic six inches away and the result sounds studio grade.",
        "How should you structure a technical tutorial? Start with the mistake viewers make, explain why it happens, and finally show the exact fix step by step.",
        "Imagine spending three hours editing a video only to lose audio sync at the end. Therefore storing timestamps in integer microseconds preserves exact alignment.",
        "And then it also does this thing where the previous speaker forgot to mention the detail.",
    ]
    segs: list[Segment] = []
    t_us = 0
    for i in range(200):
        # 3 sentences / 18s per block * 200 = 3600s (60 minutes)
        txt = topics[i % len(topics)]
        segs.append(Segment(t_us, t_us + 16_000_000, txt))
        t_us += 18_000_000
    tr = Transcript(segs, language="en", engine="synthetic-60m")

    t0 = time.monotonic()
    lex = candidates(tr, t_us, minimum=12, maximum=40, count=5, mode="lexical")
    lex_s = time.monotonic() - t0

    t1 = time.monotonic()
    sem = candidates(
        tr,
        t_us,
        minimum=12,
        maximum=40,
        count=5,
        mode="semantic",
        shortlist_cap=40,
    )
    sem_s = time.monotonic() - t1

    return {
        "source_duration_min": 60,
        "segments_count": len(segs),
        "lexical_seconds": round(lex_s, 4),
        "semantic_hierarchical_seconds": round(sem_s, 4),
        "lexical_top_starts_s": [round(c.start / US, 1) for c in lex],
        "semantic_top_clips": [
            {
                "start_s": round(c.start / US, 1),
                "end_s": round(c.end / US, 1),
                "score": c.score,
                "reasons": c.reasons,
                "text_preview": c.text[:90],
            }
            for c in sem
        ],
    }


def run_live_ollama_comparison() -> dict:
    """Compare A (lexical), B (semantic+narrative), and C (live Ollama qwen2.5:3b Director)."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    store = Store(OUT_DIR / "jobs")
    gpu_before = probe_gpu()

    base_cfg = {
        "model": str(ASR_MODEL),
        "device": "auto",
        "minimum": 6.0,
        "maximum": 18.0,
        "count": 2,
        "topic": "",
        "framing": "smart",
        "caption_preset": "bold_kinetic",
        "encoder": "auto",
        "max_bytes": 4 * 1024**3,
        "max_duration": 7200.0,
        "memory_mb": 6144,
        "asr_timeout": 600.0,
        "quality": "balanced",
        "fallback_policy": "deterministic",
    }

    # A. Lexical baseline
    j_lex = execute(store, str(SOURCE_VIDEO), {**base_cfg, "ranking_mode": "lexical"})
    # B. Deterministic semantic + narrative + multimodal
    j_sem = execute(store, str(SOURCE_VIDEO), {**base_cfg, "ranking_mode": "semantic"})
    # C. Live Ollama qwen2.5:3b Director (cold)
    j_llm_cold = execute(
        store,
        str(SOURCE_VIDEO),
        {
            **base_cfg,
            "ranking_mode": "semantic",
            "provider": "ollama",
            "provider_model": "qwen2.5:3b",
        },
    )
    gpu_after_llm = probe_gpu()
    # D. Live Ollama qwen2.5:3b Director (warm inference cache hit)
    j_llm_warm = execute(
        store,
        str(SOURCE_VIDEO),
        {
            **base_cfg,
            "ranking_mode": "semantic",
            "provider": "ollama",
            "provider_model": "qwen2.5:3b",
        },
    )

    def summarize(jid: str) -> dict:
        d = store.path(jid)
        job = store.get(jid)
        tl = json.loads((d / "timeline.json").read_text()) if (d / "timeline.json").exists() else {}
        met = json.loads((d / "metrics.json").read_text()) if (d / "metrics.json").exists() else {}
        dp = (
            json.loads((d / "director_plan.json").read_text())
            if (d / "director_plan.json").exists()
            else None
        )
        mm = (
            json.loads((d / "clip-01/multimodal.json").read_text())
            if (d / "clip-01/multimodal.json").exists()
            else None
        )
        reel = d / "clip-01/reel.mp4"
        return {
            "job_id": jid,
            "state": job["state"],
            "error": job["error"],
            "wall_seconds": round(met.get("wall_seconds", 0.0), 3),
            "top_clip": tl["clips"][0] if tl.get("clips") else None,
            "director_plan": dp,
            "multimodal": mm,
            "reel_exists": reel.is_file(),
        }

    # Build contact sheet for live Ollama Director output
    llm_reel = store.path(j_llm_cold) / "clip-01/reel.mp4"
    sheet_path = OUT_DIR / "ollama_director_sheet.png"
    if llm_reel.is_file():
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(llm_reel),
                "-vf",
                "fps=0.5,scale=360:640,tile=3x1",
                "-frames:v",
                "1",
                str(sheet_path),
            ],
            check=True,
        )

    return {
        "gpu_before": gpu_before.__dict__,
        "gpu_after_llm": gpu_after_llm.__dict__,
        "A_lexical": summarize(j_lex),
        "B_semantic_narrative": summarize(j_sem),
        "C_ollama_director_cold": summarize(j_llm_cold),
        "D_ollama_director_warm": summarize(j_llm_warm),
        "contact_sheet": str(sheet_path.relative_to(ROOT)) if sheet_path.is_file() else None,
        "human_review_status": "pending",
    }


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "long_form_benchmark": bench_long_form_podcast(),
        "live_ollama_comparison": run_live_ollama_comparison(),
    }
    (OUT_DIR / "evaluation_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["long_form_benchmark"], indent=2))
    lo = report["live_ollama_comparison"]
    for k in (
        "A_lexical",
        "B_semantic_narrative",
        "C_ollama_director_cold",
        "D_ollama_director_warm",
    ):
        print(
            k,
            lo[k]["state"],
            "wall:",
            lo[k]["wall_seconds"],
            "director:",
            bool(lo[k]["director_plan"]),
            "cached:",
            lo[k]["director_plan"]["inference"]["cached"] if lo[k]["director_plan"] else None,
            "latency_ms:",
            lo[k]["director_plan"]["inference"]["latency_ms"] if lo[k]["director_plan"] else None,
            "usage:",
            lo[k]["director_plan"]["inference"]["usage"] if lo[k]["director_plan"] else None,
        )
