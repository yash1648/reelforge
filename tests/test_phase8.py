"""Phase 8 regression tests: hardware discovery, scheduler budgets, windowed audio, cache manager."""

from __future__ import annotations

import os
import time
import wave

import numpy as np

from reelforge.cache_mgr import inspect_caches, prune_caches
from reelforge.core import US
from reelforge.hardware import discover_hardware, format_hardware_dict
from reelforge.multimodal import (
    extract_audio_features,
    extract_audio_features_from_wav,
    load_pcm16_mono,
    load_pcm16_window,
)
from reelforge.scheduler import (
    GpuSnapshot,
    admit_gpu_stage,
    recommend_render_workers,
)


def _write_test_wav(path, duration_s: float = 6.0, sr: int = 16000) -> None:
    t = np.linspace(0, duration_s, int(sr * duration_s), endpoint=False)
    sig = (0.25 * np.sin(2 * np.pi * 220 * t) + 0.1 * np.sin(2 * np.pi * 440 * t)) * 32767
    pcm = np.clip(sig, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def test_hardware_discovery_no_smoke():
    rep = discover_hardware(run_smoke_tests=False)
    data = format_hardware_dict(rep)
    assert data["cpu_logical_cores"] >= 1
    assert data["ram_total_mib"] > 0
    assert isinstance(data["dri_nodes"], list)
    assert isinstance(data["ort_providers"], list)


def test_scheduler_admission_and_worker_recommendations():
    gpu_ok = GpuSnapshot(True, "GTX 1650 Ti", 4096, 200, 3896, 5)
    gpu_low = GpuSnapshot(True, "GTX 1650 Ti", 4096, 3600, 496, 80)
    gpu_none = GpuSnapshot(False, "none", 0, 0, 0, 0)

    d_ok = admit_gpu_stage("asr_cuda_fp16", requested="auto", snap=gpu_ok)
    assert d_ok.allowed_gpu is True and d_ok.backend == "cuda"

    d_seq = admit_gpu_stage("ollama_3b", active_gpu_stages=1, max_concurrent_gpu=1, snap=gpu_ok)
    assert d_seq.allowed_gpu is False and d_seq.backend == "cpu"
    assert "Sequential" in (d_seq.reason or "")

    d_low = admit_gpu_stage("ollama_3b", snap=gpu_low)
    assert d_low.allowed_gpu is False and "Insufficient" in (d_low.reason or "")

    d_cpu = admit_gpu_stage("asr_cuda_fp16", requested="cpu", snap=gpu_ok)
    assert d_cpu.allowed_gpu is False and d_cpu.backend == "cpu"

    d_none = admit_gpu_stage("nvenc", snap=gpu_none)
    assert d_none.allowed_gpu is False and d_none.backend == "cpu"

    assert recommend_render_workers(16, 8192, 3500, "h264_nvenc") == 2
    assert recommend_render_workers(4, 3000, 1000, "h264_nvenc") == 1
    assert recommend_render_workers(2, 1024, 0, "libx264") == 1


def test_windowed_audio_matches_full_load_exactly(tmp_path):
    wav = tmp_path / "tone.wav"
    _write_test_wav(wav, duration_s=8.0, sr=16000)
    full, sr = load_pcm16_mono(wav)
    win, wsr = load_pcm16_window(wav, 2 * US, 5 * US)
    assert wsr == sr
    assert len(win) == 3 * sr

    af_full = extract_audio_features(full, sr, 2 * US, 5 * US)
    af_win = extract_audio_features_from_wav(wav, 2 * US, 5 * US)
    assert af_full == af_win

    # Out-of-bounds slice returns empty safely
    af_empty = extract_audio_features_from_wav(wav, 20 * US, 25 * US)
    assert af_empty.silence_ratio == 1.0


def test_cache_manager_quota_age_symlinks_and_active_job_safety(tmp_path):
    root = tmp_path / "rf"
    cdir = root / "cache"
    jobs = root / "jobs"
    cdir.mkdir(parents=True)
    jobs.mkdir(parents=True)

    active_file = jobs / "running_job.mp4"
    active_file.write_bytes(b"A" * 50_000)

    old_f = cdir / "old.json"
    new_f = cdir / "new.json"
    old_f.write_bytes(b"x" * 10_000)
    new_f.write_bytes(b"y" * 10_000)
    old_ts = time.time() - 40 * 86400
    os.utime(old_f, (old_ts, old_ts))

    # Symlink outside cache must be ignored completely
    outside = tmp_path / "outside.secret"
    outside.write_bytes(b"keep")
    (cdir / "escape.json").symlink_to(outside)

    stats = inspect_caches(root)
    assert stats["total_files"] == 2
    assert stats["total_bytes"] == 20_000

    # Dry-run removes nothing
    dry = prune_caches(root, max_total_bytes=12_000, dry_run=True)
    assert dry["removed_files"] == 1
    assert old_f.is_file()

    # Real prune evicts oldest, protects new_f, outside symlink target, and active jobs/
    res = prune_caches(root, max_total_bytes=12_000, max_age_days=30)
    assert res["removed_files"] == 1
    assert not old_f.exists()
    assert new_f.is_file()
    assert outside.is_file()
    assert active_file.is_file()
