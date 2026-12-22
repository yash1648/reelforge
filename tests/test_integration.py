import json
import subprocess
import sys

from reelforge.captions import captions
from reelforge.core import US, Clip, Segment, Transcript, Word
from reelforge.media import probe
from reelforge.render import render


def fixture(tmp_path):
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    return source


def test_render_encoder_failure_falls_back(tmp_path):
    source = fixture(tmp_path)
    clip = Clip(0, 2 * US, 1, [], "Hello world.")
    transcript = Transcript(
        [
            Segment(
                0,
                1500000,
                "Hello world.",
                [Word(0, 700000, "Hello"), Word(700000, 1500000, "world.")],
            )
        ]
    )
    captions(transcript, clip, tmp_path)
    result = render(source, clip, tmp_path, "fit", "nonexistent_encoder")
    assert result["encoder"] == "libx264"
    assert result["failed_encoders"] == ["nonexistent_encoder"]
    meta = probe(tmp_path / "reel.mp4")
    assert (meta["video"]["width"], meta["video"]["height"]) == (1080, 1920)
    assert meta["audio"]["codec_name"] == "aac"
    assert abs(meta["duration"] - 2 * US) < 120000


def test_cli_end_to_end_imported_transcript(tmp_path):
    source = fixture(tmp_path)
    transcript = tmp_path / "speech.json"
    transcript.write_text(
        json.dumps(
            {"segments": [{"start": 100000, "end": 1700000, "text": "Here is a complete idea."}]}
        )
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "reelforge.cli",
            "--root",
            str(tmp_path / "jobs"),
            "generate",
            str(source),
            "--transcript",
            str(transcript),
            "--minimum",
            "1",
            "--maximum",
            "2",
            "--count",
            "1",
            "--encoder",
            "libx264",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    job = json.loads(result.stdout)
    assert job["state"] == "completed"
    assert (tmp_path / "jobs" / job["id"] / "clip-01/reel.mp4").is_file()


def test_cancel_persistent_job(tmp_path, monkeypatch):
    from reelforge import pipeline
    from reelforge.core import Cancelled
    from reelforge.store import Store

    store = Store(tmp_path / "cancel-jobs")

    def ingest(*args, **kwargs):
        ident = store.jobs()[0]["id"]
        store.cancel(ident)
        assert kwargs["cancelled"]()
        raise Cancelled("Job cancelled")

    monkeypatch.setattr(pipeline, "ingest", ingest)
    ident = pipeline.execute(
        store, "source.mp4", {"max_bytes": 1000, "max_duration": 30, "memory_mb": 512}
    )
    assert store.get(ident)["state"] == "cancelled"
    assert (store.path(ident) / "metrics.json").exists()


def test_empty_transcript_persistent_failure(tmp_path):
    source = fixture(tmp_path)
    transcript = tmp_path / "empty.json"
    transcript.write_text('{"segments":[]}')
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "reelforge.cli",
            "--root",
            str(tmp_path / "jobs"),
            "analyze",
            str(source),
            "--transcript",
            str(transcript),
            "--minimum",
            "1",
            "--maximum",
            "2",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    job = json.loads(result.stdout)
    assert job["stage"] == "discover"
    assert "No complete spoken candidates" in job["error"]
