"""Runtime hardware capability discovery with bounded, vendor-aware smoke tests."""

from __future__ import annotations

import os
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .scheduler import GpuSnapshot, probe_gpu


@dataclass(frozen=True)
class RenderNode:
    path: str
    vendor_id: str
    device_id: str
    vendor_name: str


@dataclass(frozen=True)
class HardwareReport:
    cpu_model: str
    cpu_logical_cores: int
    ram_total_mib: int
    ram_available_mib: int
    nvidia_gpu: GpuSnapshot
    dri_nodes: list[RenderNode] = field(default_factory=list)
    ffmpeg_version: str = "unavailable"
    hw_encoders: dict[str, bool] = field(default_factory=dict)
    hw_decoders: dict[str, bool] = field(default_factory=dict)
    vaapi_device: str | None = None
    ct2_cuda_compute_types: list[str] = field(default_factory=list)
    ort_providers: list[str] = field(default_factory=list)
    opencv_version: str = "unavailable"


_VENDORS = {
    "0x10de": "nvidia",
    "0x1002": "amd",
    "0x8086": "intel",
}


def _read_cpu_and_mem() -> tuple[str, int, int, int]:
    model = "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.lower().startswith("model name"):
                model = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    total_mib = 0
    avail_mib = 0
    try:
        for line in Path("/proc/meminfo").read_text(errors="replace").splitlines():
            if line.startswith("MemTotal:"):
                total_mib = int(line.split()[1]) // 1024
            elif line.startswith("MemAvailable:"):
                avail_mib = int(line.split()[1]) // 1024
    except (OSError, ValueError):
        pass
    return model, os.cpu_count() or 1, total_mib, avail_mib


def _list_dri_nodes() -> list[RenderNode]:
    nodes: list[RenderNode] = []
    sys_drm = Path("/sys/class/drm")
    if not sys_drm.is_dir():
        return nodes
    for entry in sorted(sys_drm.glob("renderD*")):
        dev_path = f"/dev/dri/{entry.name}"
        try:
            vendor = (entry / "device" / "vendor").read_text().strip().lower()
            device = (entry / "device" / "device").read_text().strip().lower()
        except OSError:
            vendor, device = "unknown", "unknown"
        nodes.append(
            RenderNode(
                path=dev_path,
                vendor_id=vendor,
                device_id=device,
                vendor_name=_VENDORS.get(vendor, "other"),
            )
        )
    return nodes


def _ffmpeg_smoke(args: list[str], timeout: float = 5.0) -> bool:
    try:
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-y", *args],
            capture_output=True,
            timeout=timeout,
        )
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def discover_hardware(*, run_smoke_tests: bool = True) -> HardwareReport:
    """Discover CPU, RAM, GPUs, render nodes, ML runtimes, and bounded FFmpeg hw checks."""
    cpu_model, cores, ram_total, ram_avail = _read_cpu_and_mem()
    gpu = probe_gpu()
    dri_nodes = _list_dri_nodes()
    amd_or_intel = next((n.path for n in dri_nodes if n.vendor_name in {"amd", "intel"}), None)

    ff_ver = "unavailable"
    try:
        proc = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0 and proc.stdout:
            ff_ver = proc.stdout.splitlines()[0].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass

    hw_enc: dict[str, bool] = {}
    hw_dec: dict[str, bool] = {}
    if run_smoke_tests and ff_ver != "unavailable":
        hw_enc["libx264"] = _ffmpeg_smoke(
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=256x256:r=30:d=0.1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-f",
                "null",
                "-",
            ]
        )
        hw_enc["h264_nvenc"] = _ffmpeg_smoke(
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=256x256:r=30:d=0.1",
                "-c:v",
                "h264_nvenc",
                "-pix_fmt",
                "yuv420p",
                "-f",
                "null",
                "-",
            ]
        )
        # Skip NVIDIA (0x10de) nodes for VA-API: they can lack H.264 entrypoints or hang.
        if amd_or_intel is not None:
            hw_enc["h264_vaapi"] = _ffmpeg_smoke(
                [
                    "-vaapi_device",
                    amd_or_intel,
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=256x256:r=30:d=0.1",
                    "-vf",
                    "format=nv12,hwupload",
                    "-c:v",
                    "h264_vaapi",
                    "-f",
                    "null",
                    "-",
                ]
            )
        else:
            hw_enc["h264_vaapi"] = False
        hw_dec["cuda"] = gpu.available

    ct2_types: list[str] = []
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            ct2_types = sorted(ctranslate2.get_supported_compute_types("cuda"))
    except (ImportError, RuntimeError):
        pass

    ort_provs: list[str] = []
    try:
        import onnxruntime

        ort_provs = list(onnxruntime.get_available_providers())
    except ImportError:
        pass

    cv_ver = "unavailable"
    try:
        import cv2

        cv_ver = str(cv2.__version__)
    except ImportError:
        pass

    return HardwareReport(
        cpu_model=cpu_model,
        cpu_logical_cores=cores,
        ram_total_mib=ram_total,
        ram_available_mib=ram_avail,
        nvidia_gpu=gpu,
        dri_nodes=dri_nodes,
        ffmpeg_version=ff_ver,
        hw_encoders=hw_enc,
        hw_decoders=hw_dec,
        vaapi_device=amd_or_intel if hw_enc.get("h264_vaapi") else None,
        ct2_cuda_compute_types=ct2_types,
        ort_providers=ort_provs,
        opencv_version=cv_ver,
    )


def format_hardware_dict(report: HardwareReport) -> dict[str, Any]:
    return asdict(report)
