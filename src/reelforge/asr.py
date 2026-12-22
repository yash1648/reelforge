"""Run as a killable subprocess; models are local and never silently downloaded."""

import argparse
import ctypes
import importlib
import os
import wave
from pathlib import Path

import numpy as np

from .core import ticks, write_json


def _preload_project_cuda_libs() -> None:
    """Preload project-local CUDA 12 runtime shared libraries if installed in .venv."""
    for mod_name in ("nvidia.cublas.lib", "nvidia.cudnn.lib"):
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:
            continue
        for lib_dir in getattr(mod, "__path__", ()):
            for so_path in sorted(Path(lib_dir).glob("*.so*")):
                if ".so." in so_path.name or so_path.name.endswith(".so"):
                    try:
                        ctypes.CDLL(str(so_path), mode=ctypes.RTLD_GLOBAL)
                    except OSError:
                        pass


def transcribe(audio: str, model: str, device: str, compute_type: str | None = None) -> dict:
    _preload_project_cuda_libs()
    import ctranslate2
    from faster_whisper import WhisperModel

    allowed_types = {"float32", "float16", "int8", "int8_float16", "int8_float32"}
    if compute_type is not None and compute_type not in allowed_types:
        raise ValueError(f"Unsupported compute type: {compute_type}")

    with wave.open(audio, "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 16000):
            raise ValueError("Expected normalized mono PCM16 at 16kHz")
        samples = (
            np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(np.float32)
            / 32768.0
        )
    requested = device
    if device == "auto":
        device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
    warnings: list[str] = []
    cpu_threads = min(8, max(2, os.cpu_count() or 4))
    for backend in dict.fromkeys([device, "cpu"]):
        if backend == "cuda":
            probe_types = getattr(ctranslate2, "get_supported_compute_types", None)
            supported = probe_types("cuda") if callable(probe_types) else set()
            preferred = compute_type or (
                "int8_float16" if "int8_float16" in supported else "float32"
            )
            # Probed support can still fail at model load (e.g. missing cuDNN fp16
            # kernels), so try safer CUDA types before falling back to CPU.
            attempts = [preferred] + [t for t in ("float16", "float32") if t != preferred]
        else:
            attempts = [compute_type] if (compute_type and device == "cpu") else ["int8"]
        for compute_type_used in attempts:
            try:
                engine = WhisperModel(
                    model,
                    device=backend,
                    compute_type=compute_type_used,
                    cpu_threads=cpu_threads,
                    num_workers=1,
                    local_files_only=True,
                )
                segments, info = engine.transcribe(
                    samples,
                    word_timestamps=True,
                    vad_filter=True,
                    beam_size=5,
                    temperature=0,
                    condition_on_previous_text=False,
                )
                result = []
                for s in segments:
                    result.append(
                        {
                            "start": ticks(s.start),
                            "end": ticks(s.end),
                            "text": s.text,
                            "words": [
                                {"start": ticks(w.start), "end": ticks(w.end), "text": w.word}
                                for w in (s.words or [])
                            ],
                        }
                    )
                return {
                    "segments": result,
                    "language": info.language,
                    "engine": f"faster-whisper:{model}:{backend}:{compute_type_used}",
                    "compute_type": compute_type_used,
                    "cpu_threads": cpu_threads,
                    "warnings": warnings,
                    "requested_device": requested,
                }
            except (RuntimeError, ValueError) as exc:
                warnings.append(f"{backend}:{compute_type_used} failed ({type(exc).__name__})")
    raise RuntimeError("No ASR backend: " + "; ".join(warnings))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("audio")
    parser.add_argument("output")
    parser.add_argument("model")
    parser.add_argument("device")
    args = parser.parse_args()
    write_json(Path(args.output), transcribe(args.audio, args.model, args.device))
