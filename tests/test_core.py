import asyncio
import fcntl
import sys

import pytest

from reelforge.captions import captions, clean
from reelforge.core import (
    US,
    Cancelled,
    Clip,
    ForgeError,
    Segment,
    Timeline,
    Transcript,
    Word,
    frame_time,
    ticks,
)
from reelforge.discovery import candidates
from reelforge.media import ingest, probe
from reelforge.pipeline import recover
from reelforge.process import run
from reelforge.providers import Baseline, CompatibleAPI, ProviderError, RankRequest
from reelforge.store import Store


def test_invalid_times():
    for value in [float("nan"), float("inf"), -1]:
        with pytest.raises(ForgeError):
            ticks(value)
    for start, end in [(1.5, 5), (-1, 3), (5, 3), (0, 1001)]:
        with pytest.raises(ForgeError):
            Transcript.parse({"segments": [{"start": start, "end": end, "text": "hello"}]}, 1000)


def test_alignment_fallback():
    transcript = Transcript.parse(
        {
            "segments": [
                {
                    "start": 0,
                    "end": 1000,
                    "text": "Hello.",
                    "words": [{"start": 900, "end": 800, "text": "Hello."}],
                }
            ]
        },
        1000,
    )
    assert not transcript.segments[0].words
    assert transcript.warnings


def test_overlap_and_empty():
    with pytest.raises(ForgeError):
        Transcript.parse(
            {
                "segments": [
                    {"start": 0, "end": 100, "text": "One."},
                    {"start": 50, "end": 150, "text": "Two."},
                ]
            },
            200,
        )
    assert candidates(Transcript([]), 30 * US) == []


def test_candidates_deterministic_complete_dedup():
    transcript = Transcript(
        [
            Segment(i * 5 * US, (i + 1) * 5 * US - 200000, "Here is a complete thought.")
            for i in range(12)
        ]
    )
    result = candidates(transcript, 60 * US, 10, 20, 3)
    assert result == candidates(transcript, 60 * US, 10, 20, 3)
    assert len(result) == 3
    for a in result:
        assert a.text.endswith(".")
        for b in result:
            if a is not b:
                assert (
                    max(0, min(a.end, b.end) - max(a.start, b.start))
                    / min(a.end - a.start, b.end - b.start)
                    < 0.5
                )
    Timeline("a" * 64, 60 * US, result).validate()
    with pytest.raises(ForgeError):
        Timeline("a" * 64, 60 * US, [Clip(1000, US, 1, [], "")]).validate()


def test_caption_safety(tmp_path):
    assert clean(r"{\pos(0,0)}hello") == "pos(0,0) hello"
    transcript = Transcript(
        [
            Segment(
                0,
                2 * US,
                "Readable caption.",
                [Word(0, US, "Readable"), Word(US, 2 * US, "caption.")],
            )
        ]
    )
    captions(transcript, Clip(0, 3 * US, 1, [], ""), tmp_path)
    assert r"\kf100" in (tmp_path / "captions.ass").read_text()
    assert "00:00:02,000" in (tmp_path / "captions.srt").read_text()
    with pytest.raises(ForgeError):
        captions(Transcript([Segment(0, US, "W" * 100)]), Clip(0, 2 * US, 1, [], ""), tmp_path)
    with pytest.raises(ForgeError):
        captions(Transcript([Segment(0, US, "\U0010ffff")]), Clip(0, 2 * US, 1, [], ""), tmp_path)


def test_frame_rounding():
    assert frame_time(50001) == 33333
    assert frame_time(50001, True) == 66667


def test_job_cancel_recovery_and_path(tmp_path):
    store = Store(tmp_path)
    ident = store.create({})
    store.cancel(ident)
    assert store.cancelled(ident)
    for attack in ["../etc/passwd", "/tmp/pwn", "a;touch x"]:
        with pytest.raises(ForgeError):
            store.path(attack)
    with (store.path(ident) / "worker.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(ForgeError, match="active"):
            recover(store, ident)
    recover(store, ident)
    assert store.get(ident)["state"] == "interrupted"


def test_missing_dependency_and_cancellation():
    with pytest.raises(ForgeError, match="Missing executable"):
        run(["missing-reelforge-test-executable"])
    with pytest.raises(Cancelled):
        run([sys.executable, "-c", "import time; time.sleep(5)"], cancelled=lambda: True)
    with pytest.raises(ForgeError, match="timeout"):
        run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.1)


def test_shell_injection_never_executed(tmp_path):
    value = f";touch {tmp_path}/pwned;$(echo owned)"
    assert run([sys.executable, "-c", "import sys; print(sys.argv[1])", value]).strip() == value
    assert not (tmp_path / "pwned").exists()


def test_corrupt_and_remote(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(ForgeError):
        probe(bad)
    for url in ["http://127.0.0.1/secret", "https://youtube.com/watch?v=abc", "file:///etc/passwd"]:
        with pytest.raises(ForgeError, match="Remote ingestion disabled"):
            ingest(url, tmp_path, 1000, 30)
    with pytest.raises(ForgeError):
        ingest(str(bad), tmp_path, 1, 30)


def test_providers_reject_invalid_and_no_llm(monkeypatch):
    for url in [
        "https://example.com/v1",
        "http://localhost/v1",
        "http://user:password@127.0.0.1/v1",
        "http://127.0.0.1/secret",
    ]:
        with pytest.raises(ProviderError):
            CompatibleAPI(url, "model")
    provider = CompatibleAPI("http://127.0.0.1:11434/v1", "model")

    async def invalid(*args, **kwargs):
        return {"choices": [{"message": {"content": '{"ordered_ids":[0,0]}'}}]}

    monkeypatch.setattr(provider, "_request", invalid)
    with pytest.raises(ProviderError, match="invalid_response"):
        asyncio.run(provider.rank(RankRequest([{}, {}])))
    assert asyncio.run(Baseline().rank(RankRequest([{}, {}]))).ordered_ids == [0, 1]
