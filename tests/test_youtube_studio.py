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
