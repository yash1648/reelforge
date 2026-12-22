"""Targeted tests for Studio YouTube URL-to-reels integration (no network)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from reelforge import ingest_remote
from reelforge.core import Cancelled, ForgeError
from reelforge.server.app import create_app


def _client(tmp_path):
    token = "test-session-token-0123456789abcdef"
    app = create_app(tmp_path / "root", session_token=token, models_root=tmp_path / "models")
    return TestClient(app), {"Authorization": f"Bearer {token}"}


def test_studio_youtube_requires_rights_and_valid_url(tmp_path):
    client, headers = _client(tmp_path)
    # Missing rights confirmation
    r1 = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={
            "youtube_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
            "confirm_remote_rights": False,
        },
    )
    assert r1.status_code == 400 and "permitted" in r1.json()["detail"].lower()

    # Invalid host / scheme
    for bad in [
        "http://www.youtube.com/watch?v=jNQXAC9IVRw",
        "https://evil.example/watch?v=jNQXAC9IVRw",
        "https://www.youtube.com/playlist?list=PL123",
    ]:
        r = client.post(
            "/api/v1/jobs",
            headers=headers,
            json={"youtube_url": bad, "confirm_remote_rights": True},
        )
        assert r.status_code == 400


def test_studio_youtube_submits_job_with_allow_remote(tmp_path, monkeypatch):
    seen: list[tuple[str, dict]] = []

    def fake_execute(store, source, config, analyze=False):
        seen.append((source, config))
        ident = store.create({**config, "source": "remote"})
        store.update(ident, "completed", "complete")
        return ident

    monkeypatch.setattr("reelforge.server.app.execute", fake_execute)
    client, headers = _client(tmp_path)
    r = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={
            "youtube_url": "https://youtu.be/jNQXAC9IVRw",
            "confirm_remote_rights": True,
            "count": 1,
            "no_director": True,
        },
    )
    assert r.status_code == 202
    assert r.json()["job_id"]
    assert len(seen) == 1
    assert seen[0][0] == "https://www.youtube.com/watch?v=jNQXAC9IVRw"
    assert seen[0][1]["allow_remote"] is True


def test_ingest_youtube_cleans_up_on_cancel_and_reports_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest_remote.shutil, "which", lambda name: "/usr/bin/yt-dlp")
    progress: list[str] = []

    def fake_run(cmd, env=None, timeout=None, on_progress=None, **kwargs):
        assert "--no-netrc" not in cmd
        assert "--no-config" in cmd and "--no-exec" in cmd and "--no-playlist" in cmd
        assert "--proxy" in cmd
        # Create a partial file inside yt_download to verify cleanup on cancel.
        dl_dir = tmp_path / "yt_download"
        (dl_dir / "partial.part").write_bytes(b"partial")
        if on_progress is not None:
            on_progress("download: 50.0% 1.0MiB/s ETA 00:05")
        raise Cancelled("Job cancelled")

    monkeypatch.setattr(ingest_remote, "run", fake_run)
    with pytest.raises(Cancelled):
        ingest_remote.ingest_youtube(
            "https://www.youtube.com/watch?v=jNQXAC9IVRw",
            tmp_path,
            max_bytes=10 * 1024 * 1024,
            max_duration=120,
            on_progress=progress.append,
        )
    assert not (tmp_path / "yt_download").exists()
    assert not (tmp_path / "yt_home").exists()
    assert any("50.0%" in p for p in progress)


def test_ingest_youtube_insufficient_space_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest_remote.shutil, "which", lambda name: "/usr/bin/yt-dlp")
    from types import SimpleNamespace

    monkeypatch.setattr("reelforge.storage.shutil.disk_usage", lambda _: SimpleNamespace(free=1024))
    with pytest.raises(ForgeError, match="REELFORGE_WORKSPACE"):
        ingest_remote.ingest_youtube(
            "https://www.youtube.com/watch?v=jNQXAC9IVRw",
            tmp_path,
            max_bytes=10 * 1024 * 1024,
            max_duration=120,
        )


def test_classify_ytdlp_error_and_sanitize_diagnostic():
    samples = [
        (
            "WARNING: [youtube] No supported JavaScript runtime could be found",
            False,
            "JS challenge",
        ),
        ("ERROR: [youtube] aaaaaaaaaaa: This video is unavailable", False, "unavailable"),
        ("ERROR: Sign in to confirm you’re not a bot", False, "authentication"),
        ("ERROR: Requested format is not available", False, "No compatible"),
        ("ERROR: HTTP Error 403: Forbidden", False, "403 Forbidden"),
        ("ERROR: File is larger than max-filesize", False, "size limit"),
        ("ERROR: Merger failed during ffmpeg postprocessing", False, "FFmpeg failed"),
        ("anything", True, "Proxy rejected"),
    ]
    for raw, blocked, expected in samples:
        msg, _ = ingest_remote.classify_ytdlp_error(raw, 1, blocked=blocked)
        assert expected.lower() in msg.lower(), (raw, msg)

    sanitized = ingest_remote.sanitize_diagnostic(
        "ERROR: failed fetching https://secret.example/watch?token=abc123&sig=xyz in /tmp/work/dir"
    )
    assert "secret.example" not in sanitized
    assert "abc123" not in sanitized
    assert "xyz" not in sanitized
    assert "[url]" in sanitized and "[path]" in sanitized


def test_detect_js_runtime_and_node_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest_remote, "find_ytdlp", lambda: "/venv/bin/yt-dlp")
    monkeypatch.setattr(
        ingest_remote.shutil,
        "which",
        lambda n: (
            "/usr/bin/node"
            if n == "node"
            else ("/usr/bin/ffmpeg" if n in {"ffmpeg", "ffprobe"} else None)
        ),
    )
    from types import SimpleNamespace

    monkeypatch.setattr(
        ingest_remote.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout="v24.24.0\n", stderr=""),
    )
    rt = ingest_remote.detect_js_runtime()
    assert rt == {"name": "node", "path": "/usr/bin/node", "version": "v24.24.0", "supported": True}

    seen_cmd: list[list[str]] = []

    def fake_run(cmd, env=None, timeout=None, on_progress=None, error_sink=None, **kwargs):
        seen_cmd.append(cmd)
        if error_sink is not None:
            error_sink.append("ERROR: [youtube] aaaaaaaaaaa: This video is unavailable")
        raise ForgeError("yt-dlp failed (exit 1)")

    monkeypatch.setattr(ingest_remote, "run", fake_run)
    with pytest.raises(ingest_remote.RemoteIngestError, match="unavailable"):
        ingest_remote.ingest_youtube(
            "https://www.youtube.com/watch?v=aaaaaaaaaaa",
            tmp_path,
            max_bytes=10 * 1024 * 1024,
            max_duration=120,
        )
    assert "--js-runtimes" in seen_cmd[0]
    idx = seen_cmd[0].index("--js-runtimes")
    assert seen_cmd[0][idx + 1] == "node:/usr/bin/node"
    assert "--print" in seen_cmd[0] and "after_move:filepath" in seen_cmd[0]


def test_studio_exposes_sanitized_ingest_diagnostics(tmp_path):
    from reelforge.core import write_json
    from reelforge.store import Store

    client, headers = _client(tmp_path)
    store = Store(tmp_path / "root")
    ident = store.create({"source": "remote"})
    write_json(
        store.path(ident) / "ingest_diagnostics.json",
        {
            "error": "Video is unavailable, private, or removed",
            "diagnostic": "ERROR: [youtube] [url] unavailable",
        },
    )
    store.update(ident, "failed", "ingest", "Video is unavailable, private, or removed")
    r = client.get(f"/api/v1/jobs/{ident}", headers=headers)
    assert r.status_code == 200
    assert r.json()["diagnostics"]["diagnostic"] == "ERROR: [youtube] [url] unavailable"
