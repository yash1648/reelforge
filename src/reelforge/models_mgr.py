"""Unified local model registry, discovery, integrity verification, and safe removal."""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .asd import ASD_MODEL_REGISTRY, DIARIZATION_FEASIBILITY
from .core import ForgeError
from .providers import GTX1650TI_RECOMMENDED_MODELS
from .semantic import EMBED_MODEL_REGISTRY
from .vision import DETECTOR_REGISTRY


@dataclass(frozen=True)
class ModelStatus:
    name: str
    category: str
    interface_available: bool
    weights_installed: bool
    inference_verified: bool
    quality_validated: bool
    local_path: str | None
    size_bytes: int
    license: str
    notes: str


def _dir_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        if item.is_file() and not item.is_symlink():
            total += item.stat().st_size
    return total


def file_sha256(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024**2):
            sha.update(chunk)
    return sha.hexdigest()


def discover_models(models_root: Path) -> list[ModelStatus]:
    """Report status of all registered models without downloading anything."""
    root = models_root.expanduser().resolve()
    statuses: list[ModelStatus] = []

    # 1. ASR (Faster-Whisper small.en)
    asr_dir = root / "small.en"
    asr_ok = asr_dir.is_dir() and (asr_dir / "model.bin").is_file()
    statuses.append(
        ModelStatus(
            name="small.en",
            category="asr",
            interface_available=True,
            weights_installed=asr_ok,
            inference_verified=asr_ok,  # Verified live on CPU & CUDA in Phases 1–4
            quality_validated=False,  # Pending natural-media WER corpus
            local_path=str(asr_dir) if asr_ok else None,
            size_bytes=_dir_size(asr_dir) if asr_ok else 0,
            license="MIT",
            notes="Systran/faster-whisper-small.en",
        )
    )

    # 2. Face detectors
    haar_installed = True
    statuses.append(
        ModelStatus(
            name="haar",
            category="face_detector",
            interface_available=True,
            weights_installed=haar_installed,
            inference_verified=True,
            quality_validated=False,
            local_path="bundled:opencv-python-headless",
            size_bytes=0,
            license=str(DETECTOR_REGISTRY["haar"]["license"]),
            notes=str(DETECTOR_REGISTRY["haar"]["notes"]),
        )
    )
    yunet_file = root / "yunet" / "face_detection_yunet_2023mar.onnx"
    yunet_ok = yunet_file.is_file()
    statuses.append(
        ModelStatus(
            name="yunet",
            category="face_detector",
            interface_available=True,
            weights_installed=yunet_ok,
            inference_verified=False,
            quality_validated=False,
            local_path=str(yunet_file) if yunet_ok else None,
            size_bytes=yunet_file.stat().st_size if yunet_ok else 0,
            license=str(DETECTOR_REGISTRY["yunet"]["license"]),
            notes=str(DETECTOR_REGISTRY["yunet"]["notes"]),
        )
    )

    # 3. ONNX Embedding models
    for name, spec in EMBED_MODEL_REGISTRY.items():
        mdir = root / name
        installed = mdir.is_dir() and all((mdir / f).is_file() for f in spec["required_files"])
        statuses.append(
            ModelStatus(
                name=name,
                category="embedding",
                interface_available=True,
                weights_installed=installed,
                inference_verified=False,
                quality_validated=False,
                local_path=str(mdir) if installed else None,
                size_bytes=_dir_size(mdir) if installed else 0,
                license=str(spec["license"]),
                notes=f"{spec['repo']} (~{spec['approx_int8_mb']} MB int8)",
            )
        )

    # 4. ASD models
    for name, spec in ASD_MODEL_REGISTRY.items():
        mpath = root / name
        installed = mpath.exists() and _dir_size(mpath) > 1024
        statuses.append(
            ModelStatus(
                name=name,
                category="active_speaker",
                interface_available=True,
                weights_installed=installed,
                inference_verified=False,
                quality_validated=False,
                local_path=str(mpath) if installed else None,
                size_bytes=_dir_size(mpath) if installed else 0,
                license=str(spec["license"]),
                notes=str(spec["status"]),
            )
        )

    return statuses


def verify_model_integrity(path: Path, expected_sha256: str | None = None) -> dict[str, Any]:
    """Verify a local model file exists, is non-symlink, non-empty, and matches optional SHA-256."""
    resolved = path.expanduser()
    if resolved.is_symlink():
        raise ForgeError("Refusing symlink model file")
    if not resolved.is_file() or resolved.stat().st_size == 0:
        raise ForgeError("Model file missing or empty")
    actual = file_sha256(resolved)
    if expected_sha256 and actual.lower() != expected_sha256.lower():
        raise ForgeError("Model SHA-256 checksum mismatch")
    return {
        "path": str(resolved.resolve()),
        "size_bytes": resolved.stat().st_size,
        "sha256": actual,
        "checksum_verified": bool(expected_sha256),
    }


def remove_local_model(models_root: Path, model_name: str) -> bool:
    """Safely remove a model directory strictly inside models_root (no traversal/symlinks)."""
    if not model_name or "/" in model_name or "\\" in model_name or model_name in {".", ".."}:
        raise ForgeError("Invalid model name")
    root = models_root.expanduser().resolve()
    target = root / model_name
    if target.is_symlink():
        raise ForgeError("Refusing to remove symlink model path")
    if not target.exists():
        return False
    if target.resolve().parent != root:
        raise ForgeError("Model path escapes models root")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return True


def model_registry_summary(models_root: Path) -> dict[str, Any]:
    return {
        "models_root": str(models_root.expanduser().resolve()),
        "models": [asdict(m) for m in discover_models(models_root)],
        "ollama_recommended_4gb_vram": list(GTX1650TI_RECOMMENDED_MODELS),
        "diarization_feasibility": DIARIZATION_FEASIBILITY,
        "policy": "No models are downloaded automatically at runtime.",
    }
