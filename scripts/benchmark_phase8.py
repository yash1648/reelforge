"""Phase 8 controlled benchmarks: ASR precision/threads, render hwaccels, long-form audio, Ollama."""

from __future__ import annotations

import json
import resource
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from reelforge.asr import _preload_project_cuda_libs  # noqa: E402
from reelforge.hardware import discover_hardware, format_hardware_dict  # noqa: E402
from reelforge.scheduler import probe_gpu  # noqa: E402

CORPUS_MP4 = ROOT / "evidence" / "corpus" / "01_talking_head.mp4"
CORPUS_WAV = ROOT / "evidence" / "corpus" / "01_talking_head.wav"
MODEL_DIR = ROOT / "evidence" / "models" / "small.en"


def _bench_asr_subprocess(backend: str, compute_type: str, cpu_threads: int) -> dict:
    """Measure isolated subprocess ASR load+transcribe time, peak RSS, and text hash."""
    script = f"""
import json, resource, time, wave, numpy as np
from reelforge.asr import _preload_project_cuda_libs
_preload_project_cuda_libs()
from faster_whisper import WhisperModel
t0 = time.monotonic()
m = WhisperModel({str(MODEL_DIR)!r}, device={backend!r}, compute_type={compute_type!r}, cpu_threads={cpu_threads}, local_files_only=True)
t_load = time.monotonic() - t0
with wave.open({str(CORPUS_WAV)!r}, 'rb') as w:
    raw = w.readframes(w.getnframes())
    sr = w.getframerate()
samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
dur_s = len(samples) / sr
t1 = time.monotonic()
segs, _ = m.transcribe(samples, word_timestamps=True, vad_filter=True, beam_size=5, temperature=0, condition_on_previous_text=False)
texts = [s.text.strip() for s in segs]
t_tx = time.monotonic() - t1
rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
print(json.dumps({{
    'backend': {backend!r},
    'compute_type': {compute_type!r},
    'cpu_threads': {cpu_threads},
    'audio_duration_s': round(dur_s, 3),
    'load_s': round(t_load, 3),
    'transcribe_s': round(t_tx, 3),
    'total_s': round(t_load + t_tx, 3),
    'rtf': round((t_load + t_tx) / max(0.01, dur_s), 3),
    'peak_rss_mb': round(rss_mb, 1),
    'segment_count': len(texts),
    'word_count': sum(len(t.split()) for t in texts),
    'text_preview': ' '.join(texts)[:140],
}}))
"""
    t_wall = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        return {
            "backend": backend,
            "compute_type": compute_type,
            "cpu_threads": cpu_threads,
            "error": proc.stderr.strip()[-200:],
        }
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    data["wall_s"] = round(time.monotonic() - t_wall, 3)
    return data


def _bench_render(label: str, cmd_extra: list[str], vcodec_args: list[str], out_dir: Path) -> dict:
    """Measure identical 10s 1080x1920 fast-blur render across encoders/hwaccels."""
    out = out_dir / f"{label}.mp4"
    vf = (
        "[0:v]split[bg][fg];"
        "[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        "boxblur=8:2,scale=1080:1920:flags=bilinear[blur];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[front];"
        "[blur][front]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[v]"
    )
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-y",
        *cmd_extra,
        "-ss",
        "0",
        "-t",
        "10",
        "-i",
        str(CORPUS_MP4),
        "-filter_complex",
        vf,
        "-map",
        "[v]",
        "-map",
        "0:a:0",
        "-t",
        "10",
        *vcodec_args,
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(out),
    ]
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    elapsed = round(time.monotonic() - t0, 3)
    if proc.returncode != 0:
        return {"label": label, "error": proc.stderr.strip()[-200:], "elapsed_s": elapsed}
    return {
        "label": label,
        "elapsed_s": elapsed,
        "size_kb": round(out.stat().st_size / 1024, 1),
    }


def _bench_ollama() -> dict:
    """Measure Ollama qwen2.5:3b cold load, prompt eval, gen tok/s, and VRAM."""
    vram_before = probe_gpu().used_mib
    payload = {
        "model": "qwen2.5:3b",
        "messages": [
            {
                "role": "user",
                "content": 'Return JSON {"ordered_ids":[0],"reason":"short hook"} for 1 clip about captions.',
            }
        ],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "num_predict": 64},
        "keep_alive": "60s",
    }
    results = {}
    for run_name in ("cold_or_first", "warm_second"):
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read())
        except Exception as exc:
            return {"error": str(exc)}
        wall = round(time.monotonic() - t0, 3)
        eval_cnt = int(body.get("eval_count", 0))
        eval_ns = max(1, int(body.get("eval_duration", 1)))
        results[run_name] = {
            "wall_s": wall,
            "load_ms": round(body.get("load_duration", 0) / 1e6, 1),
            "prompt_eval_count": body.get("prompt_eval_count", 0),
            "prompt_eval_ms": round(body.get("prompt_eval_duration", 0) / 1e6, 1),
            "eval_count": eval_cnt,
            "gen_tok_per_s": round(eval_cnt / (eval_ns / 1e9), 1),
            "vram_used_mib": probe_gpu().used_mib,
        }
    # Explicitly unload and verify VRAM drop
    unload_req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps({"model": "qwen2.5:3b", "keep_alive": 0, "messages": []}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(unload_req, timeout=15):
            pass
    except Exception:
        pass
    time.sleep(1.0)
    results["vram_before_mib"] = vram_before
    results["vram_after_unload_mib"] = probe_gpu().used_mib
    return results


def _bench_long_form_wav() -> list[dict]:
    """Compare full-file load vs windowed wav.setpos() across 5/15/30/60m synthetic WAV sizes."""
    out = []
    sr = 16000
    chunk = b"\x00\x00" * sr  # 1s silence
    with tempfile.TemporaryDirectory() as td:
        for mins in (5, 15, 30, 60):
            p = Path(td) / f"{mins}m.wav"
            with wave.open(str(p), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                # Write 60s blocks quickly
                block = chunk * 60
                for _ in range(mins):
                    w.writeframes(block)
            size_mb = round(p.stat().st_size / (1024 * 1024), 2)
            t0 = time.monotonic()
            with wave.open(str(p), "rb") as w:
                w.setpos(min(w.getnframes() - 1, sr * 60))
                _ = w.readframes(sr * 15)  # 15s clip window
            win_ms = round((time.monotonic() - t0) * 1000, 3)
            out.append(
                {
                    "duration_min": mins,
                    "wav_size_mb": size_mb,
                    "full_float32_ram_mb": round(size_mb * 2.0, 2),
                    "windowed_15s_read_mb": round((sr * 15 * 4) / (1024 * 1024), 2),
                    "windowed_read_ms": win_ms,
                    "note": "Synthetic silence WAV scalability fixture (memory/IO bound proof).",
                }
            )
    return out


def main() -> None:
    _preload_project_cuda_libs()
    out_dir = ROOT / "evidence" / "phase8"
    out_dir.mkdir(parents=True, exist_ok=True)
    hw = discover_hardware(run_smoke_tests=True)
    print("Hardware:", hw.cpu_model, f"({hw.cpu_logical_cores} cores)", hw.nvidia_gpu.name)

    asr_results = []
    if CORPUS_WAV.is_file() and MODEL_DIR.is_dir():
        for backend, ctype, threads in (
            ("cuda", "float32", 4),
            ("cuda", "float16", 4),
            ("cuda", "int8_float16", 4),
            ("cuda", "int8", 4),
            ("cpu", "int8", 4),
            ("cpu", "int8", 8),
        ):
            r = _bench_asr_subprocess(backend, ctype, threads)
            asr_results.append(r)
            print("ASR:", r)

    render_results = []
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        if CORPUS_MP4.is_file():
            render_results.append(
                _bench_render(
                    "cpu_libx264",
                    [],
                    ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p"],
                    td_path,
                )
            )
            render_results.append(
                _bench_render(
                    "cpu_nvenc",
                    [],
                    ["-c:v", "h264_nvenc", "-preset", "p4", "-pix_fmt", "yuv420p"],
                    td_path,
                )
            )
            render_results.append(
                _bench_render(
                    "nvdec_nvenc",
                    ["-hwaccel", "cuda"],
                    ["-c:v", "h264_nvenc", "-preset", "p4", "-pix_fmt", "yuv420p"],
                    td_path,
                )
            )
            if hw.vaapi_device:
                # VA-API requires hwupload to nv12; run encode after CPU filtergraph
                out = td_path / "cpu_vaapi.mp4"
                vf = (
                    "[0:v]split[bg][fg];"
                    "[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
                    "boxblur=8:2,scale=1080:1920:flags=bilinear[blur];"
                    "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[front];"
                    "[blur][front]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,format=nv12,hwupload[v]"
                )
                t0 = time.monotonic()
                proc = subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-y",
                        "-vaapi_device",
                        hw.vaapi_device,
                        "-ss",
                        "0",
                        "-t",
                        "10",
                        "-i",
                        str(CORPUS_MP4),
                        "-filter_complex",
                        vf,
                        "-map",
                        "[v]",
                        "-map",
                        "0:a:0",
                        "-t",
                        "10",
                        "-c:v",
                        "h264_vaapi",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                        str(out),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                el = round(time.monotonic() - t0, 3)
                render_results.append(
                    {
                        "label": "cpu_vaapi_amd",
                        "elapsed_s": el,
                        "size_kb": round(out.stat().st_size / 1024, 1),
                    }
                    if proc.returncode == 0
                    else {
                        "label": "cpu_vaapi_amd",
                        "error": proc.stderr.strip()[-200:],
                        "elapsed_s": el,
                    }
                )
            for rr in render_results:
                print("Render:", rr)

    ollama_res = _bench_ollama()
    print("Ollama:", ollama_res)
    long_wav = _bench_long_form_wav()
    print("LongFormWAV:", long_wav)

    report = {
        "schema_version": 1,
        "hardware": format_hardware_dict(hw),
        "asr_benchmarks": asr_results,
        "render_benchmarks": render_results,
        "ollama_benchmark": ollama_res,
        "long_form_wav_scalability": long_wav,
        "driver_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1),
    }
    (out_dir / "baseline_benchmarks.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
