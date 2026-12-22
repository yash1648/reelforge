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


def transcribe(audio: str, model: str, device: str) -> dict:
    _preload_project_cuda_libs()
    import ctranslate2
    from faster_whisper import WhisperModel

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
        try:
            if backend == "cuda":
                probe_types = getattr(ctranslate2, "get_supported_compute_types", None)
                supported = probe_types("cuda") if callable(probe_types) else set()
                compute_type = "int8_float16" if "int8_float16" in supported else "float32"
            else:
                compute_type = "int8"
            engine = WhisperModel(
                model,
                device=backend,
                compute_type=compute_type,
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
                "engine": f"faster-whisper:{model}:{backend}:{compute_type}",
                "compute_type": compute_type,
                "cpu_threads": cpu_threads,
                "warnings": warnings,
                "requested_device": requested,
            }
        except (RuntimeError, ValueError):
            if backend == "cpu":
                raise
            warnings.append("CUDA inference failed; retried same model on CPU int8")
    raise RuntimeError("No ASR backend")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("audio")
    parser.add_argument("output")
    parser.add_argument("model")
    parser.add_argument("device")
    args = parser.parse_args()
    write_json(Path(args.output), transcribe(args.audio, args.model, args.device))
