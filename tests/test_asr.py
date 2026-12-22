import sys
import wave
from types import SimpleNamespace

import pytest

from reelforge.asr import transcribe


@pytest.mark.parametrize(
    "gpu_count,fail_cuda,expected",
    [(0, False, ["cpu"]), (1, True, ["cuda", "cuda", "cpu"])],
)
def test_gpu_missing_and_same_model_fallback(tmp_path, monkeypatch, gpu_count, fail_cuda, expected):
    audio = tmp_path / "audio.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes(b"\0" * 32000)
    calls = []

    class Model:
        def __init__(self, model, **kwargs):
            assert model == "unchanged-model"
            assert kwargs["local_files_only"]
            calls.append(kwargs["device"])
            if kwargs["device"] == "cuda" and fail_cuda:
                raise RuntimeError("no usable CUDA library")

        def transcribe(self, samples, **kwargs):
            assert kwargs["vad_filter"] and kwargs["word_timestamps"]
            return iter([]), SimpleNamespace(language="en")

    monkeypatch.setitem(
        sys.modules, "ctranslate2", SimpleNamespace(get_cuda_device_count=lambda: gpu_count)
    )
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Model))
    result = transcribe(str(audio), "unchanged-model", "auto")
    assert calls == expected
    assert result["segments"] == []
    assert bool(result["warnings"]) == fail_cuda


def test_native_worker_failure_cpu_retry(tmp_path, monkeypatch):
    from reelforge import pipeline
    from reelforge.core import ForgeError

    output = tmp_path / "asr.json"
    calls = []

    def run(command, **kwargs):
        calls.append(command[-1])
        if command[-1] == "cuda":
            raise ForgeError("python failed (exit -6)")
        output.write_text('{"segments":[]}')

    monkeypatch.setattr(pipeline, "run", run)
    raw = pipeline.run_asr_worker(["python", "model", "cuda"], output, 30, {})
    assert calls == ["cuda", "cpu"]
    assert raw["warnings"]
