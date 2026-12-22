"""Compare Faster-Whisper compute types on the same audio.

There is no human reference transcript in this environment, so float32 output is
used as a *pseudo-reference*: the reported WER/CER measure self-consistency
between precisions, not recognition accuracy. A genuine WER needs a human
reference and is reported as unavailable.

Usage:
    .venv/bin/python scripts/evaluate_asr_precision.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[1]
MODEL = REPO / "evidence" / "models" / "small.en"
FIXTURE = REPO / "evidence" / "fixture.mp4"
OUT_DIR = REPO / "evidence" / "phase10"
WAV = Path("/tmp/opencode/asr-precision.wav")


def worker(wav: str, model: str, compute: str, out: Path, device: str) -> int:
    sys.path.insert(0, str(REPO / "src"))
    from reelforge.asr import transcribe

    started = time.monotonic()
    result = transcribe(wav, model, device, compute_type=compute)
    result["wall_seconds"] = time.monotonic() - started
    out.write_text(json.dumps(result, indent=2))
    return 0


def sample_run(compute: str, device: str) -> dict:
    out = OUT_DIR / f"asr-{compute}.json"
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        "--wav",
        str(WAV),
        "--model",
        str(MODEL),
        "--compute",
        compute,
        "--device",
        device,
        "--out",
        str(out),
    ]
    started = time.monotonic()
    proc = subprocess.Popen(cmd)
    ps = psutil.Process(proc.pid)
    peak = 0
    while proc.poll() is None:
        try:
            peak = max(peak, ps.memory_info().rss)
            for child in ps.children(recursive=True):
                peak = max(peak, child.memory_info().rss)
        except psutil.Error:
            pass
        time.sleep(0.05)
    wall = time.monotonic() - started
    if proc.returncode != 0:
        raise SystemExit(f"worker failed for {compute}")
    data = json.loads(out.read_text())
    return {
        "compute_type": compute,
        "device_backend": data.get("engine"),
        "wall_seconds": round(wall, 3),
        "peak_rss_mib": round(peak / 1024 / 1024, 1),
        "segments": data["segments"],
        "warnings": data.get("warnings", []),
    }


def words_of(segments: list[dict]) -> list[str]:
    out = []
    for seg in segments:
        for w in seg.get("words") or []:
            text = str(w["text"]).strip()
            if text:
                out.append(text.lower())
    return out


def edit_distance(a: list, b: list) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def compare(reference: list[dict], candidate: list[dict]) -> dict:
    ref_words = words_of(reference)
    cand_words = words_of(candidate)
    ref_chars = list(" ".join(ref_words))
    cand_chars = list(" ".join(cand_words))
    return {
        "reference_words": len(ref_words),
        "candidate_words": len(cand_words),
        "word_edit_distance": edit_distance(ref_words, cand_words),
        "pseudo_wer": round(edit_distance(ref_words, cand_words) / max(1, len(ref_words)), 4),
        "pseudo_cer": round(edit_distance(ref_chars, cand_chars) / max(1, len(ref_chars)), 4),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--wav", default=str(WAV))
    ap.add_argument("--model", default=str(MODEL))
    ap.add_argument("--compute", default="")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--out", type=Path, default=OUT_DIR / "asr-worker.json")
    args = ap.parse_args()
    if args.worker:
        return worker(args.wav, args.model, args.compute, args.out, args.device)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WAV.parent.mkdir(parents=True, exist_ok=True)
    if not WAV.is_file():
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(FIXTURE),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(WAV),
            ],
            check=True,
        )

    runs = [sample_run(compute, args.device) for compute in ("float32", "float16", "int8_float16")]
    summary = {
        "audio": str(WAV),
        "model": str(MODEL),
        "device": args.device,
        "reference": "float32 (pseudo-reference, NOT a human transcript)",
        "human_reference_available": False,
        "wer_status": "unavailable_without_human_reference",
        "runs": [
            {k: r[k] for k in ("compute_type", "device_backend", "wall_seconds", "peak_rss_mib")}
            for r in runs
        ],
        "consistency_vs_float32": {
            r["compute_type"]: compare(runs[0]["segments"], r["segments"]) for r in runs[1:]
        },
        "note": "pseudo_wer/pseudo_cer measure self-consistency, not recognition quality.",
    }
    (OUT_DIR / "asr_precision_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
