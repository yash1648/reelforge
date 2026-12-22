"""Phase 9 backend API & security regression tests (FastAPI TestClient)."""

from __future__ import annotations

import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from reelforge.core import US, dump
from reelforge.creative import build_default_creative
from reelforge.server import create_app
from reelforge.store import Store


def _make_sample_mp4(path, dur: float = 2.5) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=640x360:rate=30:duration={dur}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={dur}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )


@pytest.fixture
def studio(tmp_path):
    token = "test-session-token-0123456789abcdef"
    app = create_app(tmp_path / "rf", session_token=token, models_root=tmp_path / "models")
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}
    return client, headers, tmp_path / "rf"


def test_security_boundaries_host_origin_token(studio):
    client, headers, _ = studio
    # Health is public minimal liveness
    h = client.get("/api/v1/health")
    assert h.status_code == 200 and h.json()["ok"] is True

    # Protected endpoint denies missing token
    assert client.get("/api/v1/projects").status_code == 401
    # Bad token denied
    assert (
        client.get("/api/v1/projects", headers={"Authorization": "Bearer wrong"}).status_code == 401
    )
    # DNS rebinding Host denied
    assert (
        client.get("/api/v1/projects", headers={**headers, "Host": "evil.example.com"}).status_code
        == 403
    )
    # Cross-origin Origin denied
    assert (
        client.get(
            "/api/v1/projects", headers={**headers, "Origin": "https://evil.example.com"}
        ).status_code
        == 403
    )
    # Loopback Origin allowed + security headers present
    ok = client.get("/api/v1/projects", headers={**headers, "Origin": "http://127.0.0.1:5173"})
    assert ok.status_code == 200
    assert ok.headers["x-content-type-options"] == "nosniff"
    assert ok.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in ok.headers["content-security-policy"]

    # Query-string token is accepted only on read-only streaming endpoints.
    token = headers["Authorization"].split(" ", 1)[1]
    assert client.get(f"/api/v1/projects?token={token}").status_code == 401


def test_project_crud_import_range_stream_and_safe_delete(studio, tmp_path):
    client, headers, _ = studio
    src = tmp_path / "sample.mp4"
    _make_sample_mp4(src, dur=2.0)

    r = client.post(
        "/api/v1/projects",
        json={"name": "Podcast Ep 1", "description": "Test project"},
        headers=headers,
    )
    assert r.status_code == 201
    pid = r.json()["id"]

    # Local import copies inside managed dir; original file must survive project deletion
    imp = client.post(
        f"/api/v1/projects/{pid}/import-local", json={"path": str(src)}, headers=headers
    )
    assert imp.status_code == 200
    sid = imp.json()["id"]
    assert imp.json()["width"] == 640 and imp.json()["height"] == 360

    # Range request returns 206 Partial Content
    rng = client.get(
        f"/api/v1/sources/{sid}/stream",
        headers={**headers, "Range": "bytes=0-1023"},
    )
    assert rng.status_code == 206
    assert len(rng.content) == 1024

    # Safe deletion removes managed copy ONLY, never original user file
    dele = client.delete(f"/api/v1/projects/{pid}", headers=headers)
    assert dele.status_code == 200 and dele.json()["removed_managed_sources"] == 1
    assert src.is_file()


def test_timeline_edit_artifact_allowlist_and_export_gate(studio):
    client, headers, root = studio
    store = Store(root)
    jid = store.create({"framing": "fit"})
    store.update(jid, "completed", "complete")
    cdir = store.path(jid) / "clip-01"
    cdir.mkdir()
    _make_sample_mp4(cdir / "reel.mp4", dur=2.0)
    ct = build_default_creative(2 * US, framing="fit", caption_preset="clean_minimal")
    (cdir / "creative.json").write_text(json.dumps(dump(ct)))
    (cdir / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:01,500\nHello\n")
    (cdir / "quality_report.json").write_text(
        json.dumps({"classification": "human_review_required", "quality_index": 71.0})
    )

    # Disallowed artifact blocked
    assert client.get(
        f"/api/v1/jobs/{jid}/reels/1/artifact/../../jobs.sqlite", headers=headers
    ).status_code in {400, 403, 404}
    assert (
        client.get(f"/api/v1/jobs/{jid}/reels/1/artifact/secret.env", headers=headers).status_code
        == 403
    )
    # Allowed artifact served
    srt = client.get(f"/api/v1/jobs/{jid}/reels/1/artifact/captions.srt", headers=headers)
    assert srt.status_code == 200 and "Hello" in srt.text

    # Timeline edit validates & records revision
    edited = dump(ct)
    edited["caption_preset"] = "bold_kinetic"
    edited["reduced_motion"] = True
    up = client.put(
        f"/api/v1/jobs/{jid}/reels/1/timeline",
        json={"creative": edited, "note": "Switch to bold kinetic"},
        headers=headers,
    )
    assert up.status_code == 200 and up.json()["revision"] == 1

    # Invalid framing rejected before saving
    bad = dump(ct)
    bad["framing"] = "invalid_layout"
    assert (
        client.put(
            f"/api/v1/jobs/{jid}/reels/1/timeline",
            json={"creative": bad},
            headers=headers,
        ).status_code
        == 400
    )

    # Export gate blocks human_review_required without explicit acknowledgement
    assert (
        client.post(
            f"/api/v1/jobs/{jid}/reels/1/export",
            json={"acknowledge_warnings": False},
            headers=headers,
        ).status_code
        == 409
    )
    exp = client.post(
        f"/api/v1/jobs/{jid}/reels/1/export",
        json={"acknowledge_warnings": True},
        headers=headers,
    )
    assert exp.status_code == 200
    assert exp.json()["auto_published"] is False
    assert "reel.mp4" in exp.json()["exported_files"]


def test_feedback_hardware_cache_providers_and_assets(studio, tmp_path):
    client, headers, _ = studio
    # Hardware (no smoke for speed)
    hw = client.get("/api/v1/hardware?smoke=false", headers=headers)
    assert hw.status_code == 200 and hw.json()["cpu_logical_cores"] >= 1

    # Cache status + dry-run prune
    cs = client.get("/api/v1/cache", headers=headers)
    assert cs.status_code == 200 and "categories" in cs.json()
    cp = client.post("/api/v1/cache/prune", json={"max_mb": 100, "dry_run": True}, headers=headers)
    assert cp.status_code == 200 and cp.json()["dry_run"] is True

    # Providers list shows codex/agy/opencode NOT authorized
    provs = client.get("/api/v1/providers", headers=headers)
    assert provs.status_code == 200
    by_name = {p["name"]: p for p in provs.json()}
    for disabled in ("codex", "agy", "opencode"):
        assert by_name[disabled]["authorized"] is False

    # Feedback add/list/export
    fb = client.post(
        "/api/v1/feedback",
        json={
            "job_id": "a" * 32,
            "candidate_idx": 0,
            "decision": "accept",
            "hook_rating": 4,
            "completeness_rating": 5,
            "notes": "Real test review",
        },
        headers=headers,
    )
    assert fb.status_code == 200 and fb.json()["saved"] is True
    assert len(client.get("/api/v1/feedback", headers=headers).json()) == 1

    # Asset upload, search, delete
    img = tmp_path / "badge.png"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=violet:s=64x64:d=0.1",
            "-frames:v",
            "1",
            str(img),
        ],
        check=True,
    )
    with img.open("rb") as f:
        up = client.post(
            "/api/v1/assets",
            files={"file": ("badge.png", f, "image/png")},
            data={
                "kind": "image",
                "license": "CC0",
                "provenance": "unit-test",
                "tags": "badge,test",
            },
            headers=headers,
        )
    assert up.status_code == 200
    aid = up.json()["asset_id"]
    assert len(client.get("/api/v1/assets?q=badge", headers=headers).json()) == 1
    assert client.delete(f"/api/v1/assets/{aid}", headers=headers).status_code == 200


def test_range_errors_symlink_escape_and_invalid_upload(studio, tmp_path):
    client, headers, root = studio
    store = Store(root)
    jid = store.create({"framing": "fit"})
    store.update(jid, "completed", "complete")
    cdir = store.path(jid) / "clip-01"
    cdir.mkdir()
    _make_sample_mp4(cdir / "reel.mp4", dur=1.0)

    video = f"/api/v1/jobs/{jid}/reels/1/video"
    # Unsatisfiable and malformed Range headers are rejected, not silently clamped.
    assert client.get(video, headers={**headers, "Range": "bytes=99999999-"}).status_code == 416
    assert client.get(video, headers={**headers, "Range": "bytes=abc-def"}).status_code == 416
    ok = client.get(video, headers={**headers, "Range": "bytes=0-99"})
    assert ok.status_code == 206 and len(ok.content) == 100

    # Symlinked artifact escaping the clip directory is refused.
    (cdir / "captions.srt").symlink_to("/etc/passwd")
    assert (
        client.get(f"/api/v1/jobs/{jid}/reels/1/artifact/captions.srt", headers=headers).status_code
        == 400
    )

    # Invalid project identifiers never touch the filesystem.
    assert client.get("/api/v1/projects/../../etc", headers=headers).status_code == 404
    assert client.delete("/api/v1/projects/not-a-hex-id", headers=headers).status_code == 404

    # A non-media upload with a video extension is rejected and leaves no residue.
    pid = client.post("/api/v1/projects", json={"name": "Uploads"}, headers=headers).json()["id"]
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video" * 100)
    with junk.open("rb") as f:
        bad = client.post(
            f"/api/v1/projects/{pid}/import",
            files={"file": ("junk.mp4", f, "video/mp4")},
            headers=headers,
        )
    assert bad.status_code == 400
    assert list((root / "studio_sources").iterdir()) == []


def test_concurrent_timeline_edits_record_every_revision(studio):
    from concurrent.futures import ThreadPoolExecutor

    client, headers, root = studio
    store = Store(root)
    jid = store.create({"framing": "fit"})
    store.update(jid, "completed", "complete")
    cdir = store.path(jid) / "clip-01"
    cdir.mkdir()
    ct = build_default_creative(2 * US, framing="fit", caption_preset="clean_minimal")
    (cdir / "creative.json").write_text(json.dumps(dump(ct)))
    url = f"/api/v1/jobs/{jid}/reels/1/timeline"

    def edit(i: int):
        payload = dump(ct)
        payload["reduced_motion"] = bool(i % 2)
        return client.put(url, json={"creative": payload, "note": f"edit {i}"}, headers=headers)

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(edit, range(8)))
    assert all(r.status_code == 200 for r in responses)

    revisions = json.loads((cdir / "timeline_revisions.json").read_text())
    assert len(revisions) == 8
    assert sorted(r["revision"] for r in revisions) == list(range(1, 9))
