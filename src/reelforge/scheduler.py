"""Hardware-aware GPU/VRAM scheduling for GTX 1650 Ti (4096 MiB) and CPU fallbacks."""

from __future__ import annotations

import gc
import time
from dataclasses import dataclass

from .core import ForgeError
from .process import run

# Conservative VRAM reservations (MiB) calibrated for 4096 MiB GPUs (e.g., GTX 1650 Ti).
STAGE_VRAM_BUDGET_MIB: dict[str, int] = {
    "asr_cuda_fp16": 1100,
    "asr_cuda_fp32": 1600,
    "ollama_3b": 2400,
    "nvenc": 350,
    "onnx_embed": 400,
    "asd": 1200,
}


@dataclass(frozen=True)
class GpuSnapshot:
    available: bool
    name: str
    total_mib: int
    used_mib: int
    free_mib: int
    utilization_pct: int


@dataclass(frozen=True)
class AdmissionDecision:
    allowed_gpu: bool
    backend: str
    stage: str
    required_mib: int
    free_mib: int
    reason: str | None = None


def probe_gpu() -> GpuSnapshot:
    """Query current GPU VRAM and utilization safely via nvidia-smi."""
    try:
        out = run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            timeout=5,
        ).strip()
        line = out.splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        return GpuSnapshot(
            available=True,
            name=parts[0],
            total_mib=int(parts[1]),
            used_mib=int(parts[2]),
            free_mib=int(parts[3]),
            utilization_pct=int(parts[4]),
        )
    except (ForgeError, OSError, ValueError, IndexError):
        return GpuSnapshot(False, "none", 0, 0, 0, 0)


def admit_gpu_stage(
    stage: str,
    *,
    requested: str = "auto",
    min_free_mib: int | None = None,
    active_gpu_stages: int = 0,
    max_concurrent_gpu: int = 1,
    snap: GpuSnapshot | None = None,
) -> AdmissionDecision:
    """Admission control preventing concurrent GPU model residency on low-VRAM hardware."""
    required = min_free_mib if min_free_mib is not None else STAGE_VRAM_BUDGET_MIB.get(stage, 1200)
    if requested == "cpu":
        return AdmissionDecision(False, "cpu", stage, required, 0, "CPU explicitly requested")
    if active_gpu_stages >= max_concurrent_gpu:
        return AdmissionDecision(
            False,
            "cpu",
            stage,
            required,
            0,
            f"Sequential GPU guard: {active_gpu_stages} active GPU stage(s) >= {max_concurrent_gpu}",
        )
    gpu = snap if snap is not None else probe_gpu()
    if not gpu.available:
        return AdmissionDecision(False, "cpu", stage, required, 0, "No NVIDIA GPU available")
    if gpu.free_mib < required:
        return AdmissionDecision(
            False,
            "cpu",
            stage,
            required,
            gpu.free_mib,
            f"Insufficient free VRAM ({gpu.free_mib} MiB < {required} MiB); routed {stage} to CPU",
        )
    return AdmissionDecision(True, "cuda", stage, required, gpu.free_mib, None)


def choose_asr_device(requested: str, *, min_cuda_free_mib: int = 1100) -> tuple[str, str | None]:
    """Select CUDA or CPU conservatively based on live free VRAM to avoid OOM."""
    decision = admit_gpu_stage("asr_cuda_fp16", requested=requested, min_free_mib=min_cuda_free_mib)
    if decision.allowed_gpu:
        return "cuda", None
    warn = decision.reason if requested == "cuda" else None
    if requested == "auto" and decision.free_mib > 0:
        warn = decision.reason
    return "cpu", warn


def recommend_render_workers(
    cpu_cores: int,
    ram_available_mib: int,
    gpu_free_mib: int,
    encoder: str,
) -> int:
    """Conservative bounded parallelism avoiding VRAM/RAM thrashing."""
    by_ram = max(1, ram_available_mib // 2048)
    by_cpu = max(1, cpu_cores // 4)
    if encoder == "h264_nvenc":
        by_gpu = max(1, min(2, gpu_free_mib // 900)) if gpu_free_mib >= 900 else 1
        return min(by_ram, by_gpu, 2)
    return min(by_ram, by_cpu, 2)


def verify_vram_released(max_used_mib: int, *, wait_s: float = 2.0) -> tuple[bool, int]:
    """Poll nvidia-smi briefly to confirm GPU memory returned under threshold after unload."""
    deadline = time.monotonic() + wait_s
    used = probe_gpu().used_mib
    while used > max_used_mib and time.monotonic() < deadline:
        time.sleep(0.25)
        used = probe_gpu().used_mib
    return used <= max_used_mib, used


def release_stage_resources() -> None:
    """Explicitly release Python-held buffers between heavy pipeline stages."""
    gc.collect()
