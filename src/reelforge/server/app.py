"""Versioned, loopback-only FastAPI backend for ReelForge Studio."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import os
import shutil
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ..assets import AssetLibrary
from ..cache_mgr import inspect_caches, prune_caches
from ..captions import captions
from ..config import UserConfig, load_user_config, save_user_config
from ..core import US, Clip, ForgeError, Transcript, dump, write_json
from ..creative import (
    AudioTreatment,
    CreativeTimeline,
    EffectEvent,
    GraphicLayer,
    OverlayLayer,
    TextLayer,
    TransitionEvent,
)
from ..feedback import FeedbackStore
from ..hardware import discover_hardware, format_hardware_dict
from ..ingest_remote import validate_youtube_url
from ..media import encoder_works, probe
from ..models_mgr import model_registry_summary, verify_model_integrity
from ..pipeline import execute, recover
from ..providers import create_provider, list_provider_statuses
from ..qa import QualityPolicy, run_full_qa
from ..render import render
from ..storage import require_space, snapshot
from ..store import Store
from ..vision import VisionPlan
from .projects import ProjectStore
from .schemas import (
    CachePruneRequest,
    ExportRequest,
    FeedbackCreateRequest,
    JobCreateRequest,
    LocalImportRequest,
    ModelVerifyRequest,
    ProjectCreate,
    SettingsUpdateRequest,
    TimelineUpdateRequest,
)
from .security import (
    ALLOWED_ARTIFACTS,
    generate_session_token,
    is_allowed_host,
    is_allowed_origin,
    safe_child,
    verify_session,
)

MAX_UPLOAD_BYTES = 2 * 1024**3  # 2 GiB safety cap
ALLOWED_VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".m4v"})


def _parse_creative_dict(raw: dict[str, Any]) -> CreativeTimeline:
    audio_raw = raw.get("audio") or {}
    t_in_raw = raw.get("transition_in") or {}
    t_out_raw = raw.get("transition_out") or {}
    ct = CreativeTimeline(
        duration_us=int(raw["duration_us"]),
        framing=str(raw["framing"]),
        caption_preset=str(raw["caption_preset"]),
        editing_intensity=str(raw.get("editing_intensity", "balanced")),
        reduced_motion=bool(raw.get("reduced_motion", False)),
        text_layers=[TextLayer(**x) for x in raw.get("text_layers", [])],
        graphic_layers=[GraphicLayer(**x) for x in raw.get("graphic_layers", [])],
        overlay_layers=[OverlayLayer(**x) for x in raw.get("overlay_layers", [])],
        effects=[EffectEvent(**x) for x in raw.get("effects", [])],
        transition_in=TransitionEvent(
            kind=str(t_in_raw.get("kind", "hard_cut")),
            duration_us=int(t_in_raw.get("duration_us", 0)),
        ),
        transition_out=TransitionEvent(
            kind=str(t_out_raw.get("kind", "hard_cut")),
            duration_us=int(t_out_raw.get("duration_us", 0)),
        ),
        audio=AudioTreatment(
            target_lufs=float(audio_raw.get("target_lufs", -14.0)),
            true_peak_dbtp=float(audio_raw.get("true_peak_dbtp", -1.0)),
            highpass_hz=int(audio_raw.get("highpass_hz", 80)),
            compress=bool(audio_raw.get("compress", True)),
            denoise=bool(audio_raw.get("denoise", False)),
            fade_in_ms=int(audio_raw.get("fade_in_ms", 60)),
            fade_out_ms=int(audio_raw.get("fade_out_ms", 120)),
            music_asset_id=audio_raw.get("music_asset_id"),
            music_duck_db=float(audio_raw.get("music_duck_db", -16.0)),
        ),
    )
    ct.validate()
    return ct


def _range_file_response(path: Path, request: Request, media_type: str = "video/mp4"):
    """Serve video/audio with HTTP Range support for smooth scrubbing without loading whole file."""
    file_size = path.stat().st_size
    range_hdr = request.headers.get("range")
    if not range_hdr or not range_hdr.startswith("bytes="):
        return FileResponse(path, media_type=media_type, headers={"Accept-Ranges": "bytes"})
    spec = range_hdr[6:].split(",")[0].strip()
    start_s, _, end_s = spec.partition("-")
    try:
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else file_size - 1
    except ValueError as exc:
        raise HTTPException(status_code=416, detail="Invalid Range header") from exc
    start = max(0, start)
    end = min(file_size - 1, end)
    if start > end:
        raise HTTPException(status_code=416, detail="Range not satisfiable")
    chunk_len = end - start + 1

    def _iter():
        with path.open("rb") as f:
            f.seek(start)
            remaining = chunk_len
            while remaining > 0:
                data = f.read(min(65536, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        _iter(),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_len),
        },
    )


def _read_json_if(path: Path) -> Any:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def create_app(
    root: Path | None = None,
    *,
    session_token: str | None = None,
    static_dir: Path | None = None,
    models_root: Path | None = None,
) -> FastAPI:
    app_root = (root or Path(".reelforge")).resolve()
    app_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    token = session_token or generate_session_token()
    m_root = (models_root or Path("evidence/models")).resolve()
    projects = ProjectStore(app_root)
    active_threads: dict[str, threading.Thread] = {}
    hw_cache: dict[str, Any] = {"ts": 0.0, "data": None}
    pending_jobs: dict[str, dict[str, Any]] = {}
    pending_lock = threading.Lock()
    timeline_lock = threading.Lock()

    app = FastAPI(
        title="ReelForge Studio API",
        version="0.9.0-alpha",
        docs_url="/api/v1/docs",
        redoc_url=None,
    )
    app.state.session_token = token
    app.state.root = app_root

    def auth_dep(request: Request) -> None:
        verify_session(request, token)

    @app.middleware("http")
    async def security_headers_and_host(request: Request, call_next):
        if not is_allowed_host(request.headers.get("host")):
            return JSONResponse({"detail": "Disallowed Host header"}, status_code=403)
        if request.url.path.startswith("/api/") and not is_allowed_origin(
            request.headers.get("origin")
        ):
            return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "media-src 'self' blob:; "
            "connect-src 'self'; "
            "font-src 'self' data:; "
            "object-src 'none'; "
            "base-uri 'none'; "
            "frame-ancestors 'none'"
        )
        return resp

    # --- Public minimal liveness ---
    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": "0.9.0-alpha", "remote_youtube": "disabled_unverified"}

    @app.get("/api/v1/session", dependencies=[Depends(auth_dep)])
    def session_info() -> dict[str, Any]:
        return {"authenticated": True, "root": str(app_root), "version": "0.9.0-alpha"}

    # --- Projects ---
    @app.get("/api/v1/projects", dependencies=[Depends(auth_dep)])
    def list_projects() -> list[dict[str, Any]]:
        store = Store(app_root)
        all_jobs = {j["id"]: j for j in store.jobs()}
        out = []
        for p in projects.list_projects():
            reel_count = 0
            recent_state = None
            for jid in p["job_ids"]:
                j = all_jobs.get(jid)
                if j:
                    if recent_state is None:
                        recent_state = j["state"]
                    jdir = app_root / jid
                    manifest = _read_json_if(jdir / "manifest.json")
                    if isinstance(manifest, dict):
                        reel_count += int(manifest.get("reel_count", 0))
            out.append({**p, "reel_count": reel_count, "latest_job_state": recent_state})
        return out

    @app.post(
        "/api/v1/projects", status_code=status.HTTP_201_CREATED, dependencies=[Depends(auth_dep)]
    )
    def create_project(payload: ProjectCreate) -> dict[str, Any]:
        try:
            return projects.create_project(payload.name, payload.description)
        except ForgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/projects/{project_id}", dependencies=[Depends(auth_dep)])
    def get_project(project_id: str) -> dict[str, Any]:
        try:
            return projects.get_project(project_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/v1/projects/{project_id}", dependencies=[Depends(auth_dep)])
    def delete_project(project_id: str) -> dict[str, Any]:
        try:
            return projects.delete_project(project_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Source import & Range preview ---
    def _ingest_managed_source(
        project_id: str, src_file: Path, orig_name: str, *, owned_upload: bool = False
    ) -> dict[str, Any]:
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTS:
            raise HTTPException(status_code=400, detail=f"Unsupported video extension: {ext}")
        managed_name = f"{uuid.uuid4().hex}{ext}"
        dest = projects.sources_dir / managed_name
        try:
            if owned_upload:
                src_file.replace(dest)
            else:
                snapshot(src_file, dest, MAX_UPLOAD_BYTES)
            os.chmod(dest, 0o600)
            size_bytes = dest.stat().st_size
            if size_bytes <= 0 or size_bytes > MAX_UPLOAD_BYTES:
                raise ForgeError("Source size outside allowed bounds")
            sha = hashlib.sha256()
            with dest.open("rb") as f:
                while chunk := f.read(1024 * 1024):
                    sha.update(chunk)
            meta = probe(dest)
            return projects.register_source(
                project_id,
                original_name=orig_name,
                managed_name=managed_name,
                sha256=sha.hexdigest(),
                size_bytes=size_bytes,
                meta=meta,
            )
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=f"Invalid media source: {exc}") from exc

    @app.post("/api/v1/projects/{project_id}/import", dependencies=[Depends(auth_dep)])
    async def import_upload(project_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
        try:
            projects.get_project(project_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        orig = Path(file.filename or "upload.mp4").name
        ext = Path(orig).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTS:
            raise HTTPException(status_code=400, detail=f"Unsupported video extension: {ext}")
        tmp = projects.sources_dir / f".upload-{uuid.uuid4().hex}{ext}"
        total = 0
        try:
            with tmp.open("wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="Upload exceeds 2 GiB limit")
                    require_space(projects.sources_dir, len(chunk))
                    out.write(chunk)
            return _ingest_managed_source(project_id, tmp, orig, owned_upload=True)
        except ForgeError as exc:
            raise HTTPException(status_code=507, detail=str(exc)) from exc
        finally:
            tmp.unlink(missing_ok=True)

    @app.post("/api/v1/projects/{project_id}/import-local", dependencies=[Depends(auth_dep)])
    def import_local(project_id: str, payload: LocalImportRequest) -> dict[str, Any]:
        try:
            projects.get_project(project_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        src = Path(payload.path).expanduser().resolve()
        if src.is_symlink() or not src.is_file():
            raise HTTPException(status_code=400, detail="Source must be an existing regular file")
        return _ingest_managed_source(project_id, src, src.name)

    @app.get("/api/v1/sources/{source_id}/stream", dependencies=[Depends(auth_dep)])
    def stream_source(source_id: str, request: Request):
        try:
            path = projects.source_path(source_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        mtype = mimetypes.guess_type(path.name)[0] or "video/mp4"
        return _range_file_response(path, request, mtype)

    # --- Jobs & SSE streaming ---
    def _run_job_bg(
        ticket: str, req: JobCreateRequest, src_path: str, *, allow_remote: bool = False
    ) -> None:
        store = Store(app_root)
        cfg = req.model_dump(
            exclude={
                "project_id",
                "source_id",
                "source_path",
                "youtube_url",
                "confirm_remote_rights",
                "no_director",
            }
        )
        cfg["director"] = not req.no_director
        cfg["allow_remote"] = allow_remote
        cfg["max_bytes"] = 4 * 1024**3
        cfg["max_duration"] = 7200.0
        cfg["memory_mb"] = 6144
        cfg["asr_timeout"] = 3600.0
        cfg["model"] = str(Path(req.model).expanduser().resolve())
        if req.transcript:
            cfg["transcript"] = str(Path(req.transcript).expanduser().resolve())
        else:
            cfg.pop("transcript", None)
        try:
            # Capture created job ID by diffing before/after? Better: record via wrapper list.
            before = {j["id"] for j in store.jobs()}
            ident = execute(store, src_path, cfg, analyze=False)
            with pending_lock:
                pending_jobs[ticket] = {"status": "done", "job_id": ident}
            if req.project_id:
                try:
                    projects.attach_job(req.project_id, ident)
                except ForgeError:
                    pass
            _ = before
        except Exception as exc:
            with pending_lock:
                pending_jobs[ticket] = {"status": "error", "error": type(exc).__name__}

    @app.get("/api/v1/jobs", dependencies=[Depends(auth_dep)])
    def list_jobs() -> list[dict[str, Any]]:
        store = Store(app_root)
        out = []
        for j in store.jobs():
            jdir = app_root / j["id"]
            manifest = _read_json_if(jdir / "manifest.json")
            out.append(
                {
                    **j,
                    "config": json.loads(j["config"])
                    if isinstance(j["config"], str)
                    else j["config"],
                    "reel_count": manifest.get("reel_count", 0)
                    if isinstance(manifest, dict)
                    else 0,
                    "job_qa_issues": manifest.get("job_qa_issues", [])
                    if isinstance(manifest, dict)
                    else [],
                    "diagnostics": _read_json_if(jdir / "ingest_diagnostics.json"),
                }
            )
        return out

    @app.post(
        "/api/v1/jobs", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(auth_dep)]
    )
    def create_job(req: JobCreateRequest) -> dict[str, Any]:
        if req.minimum > req.maximum:
            raise HTTPException(status_code=400, detail="minimum must be <= maximum")
        allow_remote = False
        if req.source_id:
            try:
                src_path = str(projects.source_path(req.source_id))
            except ForgeError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        elif req.source_path:
            p = Path(req.source_path).expanduser().resolve()
            if p.is_symlink() or not p.is_file():
                raise HTTPException(status_code=400, detail="Invalid source_path")
            src_path = str(p)
        elif req.youtube_url:
            if not req.confirm_remote_rights:
                raise HTTPException(
                    status_code=400,
                    detail="Confirm that downloading and processing this video is permitted",
                )
            try:
                _, src_path = validate_youtube_url(req.youtube_url)
            except ForgeError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            allow_remote = True
        else:
            raise HTTPException(
                status_code=400, detail="source_id, source_path, or youtube_url is required"
            )

        ticket = uuid.uuid4().hex
        with pending_lock:
            pending_jobs[ticket] = {"status": "starting", "job_id": None}
        # Initialize schema/WAL before spawning the worker thread to avoid first-open lock contention.
        store = Store(app_root)
        t = threading.Thread(
            target=_run_job_bg,
            args=(ticket, req, src_path),
            kwargs={"allow_remote": allow_remote},
            daemon=True,
        )
        active_threads[ticket] = t
        t.start()
        # Brief wait so fast submissions return the real SQLite job_id immediately when available.
        deadline = time.monotonic() + 0.6
        found_id: str | None = None
        while time.monotonic() < deadline:
            with pending_lock:
                st = pending_jobs.get(ticket, {})
                if st.get("job_id"):
                    found_id = st["job_id"]
                    break
            jobs = store.jobs()
            if jobs and time.time() - float(jobs[0]["created"]) < 2.0:
                found_id = jobs[0]["id"]
                break
            time.sleep(0.05)
        return {"ticket": ticket, "job_id": found_id, "state": "running"}

    @app.get("/api/v1/jobs/{job_id}", dependencies=[Depends(auth_dep)])
    def get_job(job_id: str) -> dict[str, Any]:
        store = Store(app_root)
        try:
            job = store.get(job_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        jdir = store.path(job_id)
        return {
            **job,
            "config": json.loads(job["config"])
            if isinstance(job["config"], str)
            else job["config"],
            "source": _read_json_if(jdir / "source.json"),
            "manifest": _read_json_if(jdir / "manifest.json"),
            "metrics": _read_json_if(jdir / "metrics.json"),
            "review_queue": _read_json_if(jdir / "review_queue.json"),
            "diagnostics": _read_json_if(jdir / "ingest_diagnostics.json"),
        }

    @app.post("/api/v1/jobs/{job_id}/cancel", dependencies=[Depends(auth_dep)])
    def cancel_job(job_id: str) -> dict[str, Any]:
        store = Store(app_root)
        try:
            store.cancel(job_id)
            return store.get(job_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/jobs/{job_id}/recover", dependencies=[Depends(auth_dep)])
    def recover_job(job_id: str) -> dict[str, Any]:
        store = Store(app_root)
        try:
            recover(store, job_id)
            return store.get(job_id)
        except ForgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/jobs/{job_id}/events", dependencies=[Depends(auth_dep)])
    async def job_events(job_id: str, request: Request):
        store = Store(app_root)
        try:
            store.get(job_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        async def _stream():
            last_sig = ""
            while True:
                if await request.is_disconnected():
                    break
                try:
                    j = store.get(job_id)
                except ForgeError:
                    yield 'event: error\ndata: {"detail":"job removed"}\n\n'
                    break
                sig = f"{j['state']}:{j['stage']}:{j['updated']}:{j['cancel']}"
                if sig != last_sig:
                    payload = json.dumps(
                        {
                            "id": j["id"],
                            "state": j["state"],
                            "stage": j["stage"],
                            "cancel": bool(j["cancel"]),
                            "error": j["error"],
                            "updated": j["updated"],
                        }
                    )
                    yield f"event: status\ndata: {payload}\n\n"
                    last_sig = sig
                if j["state"] in {"completed", "failed", "cancelled", "interrupted"}:
                    yield "event: end\ndata: {}\n\n"
                    break
                await asyncio.sleep(0.4)

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # --- Reels, Video Preview, Timeline Editing & Re-render ---
    def _clip_dir(job_id: str, reel_index: int) -> Path:
        if reel_index < 1 or reel_index > 99:
            raise HTTPException(status_code=400, detail="Invalid reel index")
        store = Store(app_root)
        try:
            jdir = store.path(job_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        cdir = jdir / f"clip-{reel_index:02}"
        if not cdir.is_dir() or cdir.is_symlink():
            raise HTTPException(status_code=404, detail="Reel not found")
        return cdir

    @app.get("/api/v1/jobs/{job_id}/reels", dependencies=[Depends(auth_dep)])
    def list_reels(job_id: str) -> list[dict[str, Any]]:
        store = Store(app_root)
        try:
            jdir = store.path(job_id)
        except ForgeError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        reels = []
        for cdir in sorted(jdir.glob("clip-*")):
            if not cdir.is_dir() or cdir.is_symlink():
                continue
            try:
                idx = int(cdir.name.split("-")[1])
            except (IndexError, ValueError):
                continue
            bundle = _read_json_if(cdir / "bundle.json")
            qrep = _read_json_if(cdir / "quality_report.json")
            creative = _read_json_if(cdir / "creative.json")
            reels.append(
                {
                    "reel_index": idx,
                    "has_video": (cdir / "reel.mp4").is_file(),
                    "bundle": bundle,
                    "quality_report": qrep,
                    "creative": creative,
                }
            )
        return reels

    @app.get("/api/v1/jobs/{job_id}/reels/{reel_index}/video", dependencies=[Depends(auth_dep)])
    def stream_reel(job_id: str, reel_index: int, request: Request):
        cdir = _clip_dir(job_id, reel_index)
        vpath = safe_child(cdir, "reel.mp4")
        if not vpath.is_file():
            raise HTTPException(status_code=404, detail="Reel video missing")
        return _range_file_response(vpath, request, "video/mp4")

    @app.get(
        "/api/v1/jobs/{job_id}/reels/{reel_index}/artifact/{name}",
        dependencies=[Depends(auth_dep)],
    )
    def get_artifact(job_id: str, reel_index: int, name: str):
        if name not in ALLOWED_ARTIFACTS:
            raise HTTPException(status_code=403, detail="Artifact not allowlisted")
        cdir = _clip_dir(job_id, reel_index)
        path = safe_child(cdir, name)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Artifact not found")
        mtype = "application/json" if name.endswith(".json") else "text/plain; charset=utf-8"
        return FileResponse(path, media_type=mtype, filename=name)

    @app.get("/api/v1/jobs/{job_id}/reels/{reel_index}/timeline", dependencies=[Depends(auth_dep)])
    def get_timeline(job_id: str, reel_index: int) -> dict[str, Any]:
        cdir = _clip_dir(job_id, reel_index)
        creative = _read_json_if(cdir / "creative.json")
        revisions = _read_json_if(cdir / "timeline_revisions.json") or []
        if creative is None:
            raise HTTPException(status_code=404, detail="Creative timeline not found")
        return {"creative": creative, "revisions": revisions}

    @app.put("/api/v1/jobs/{job_id}/reels/{reel_index}/timeline", dependencies=[Depends(auth_dep)])
    def update_timeline(
        job_id: str, reel_index: int, payload: TimelineUpdateRequest
    ) -> dict[str, Any]:
        cdir = _clip_dir(job_id, reel_index)
        try:
            validated = _parse_creative_dict(payload.creative)
        except (KeyError, TypeError, ValueError, ForgeError) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid timeline: {exc}") from exc
        with timeline_lock:
            revisions: list[dict[str, Any]] = _read_json_if(cdir / "timeline_revisions.json") or []
            prev = _read_json_if(cdir / "creative.json")
            revisions.append(
                {
                    "revision": len(revisions) + 1,
                    "timestamp": time.time(),
                    "note": payload.note,
                    "creative": dump(validated),
                }
            )
            write_json(cdir / "timeline_revisions.json", revisions[-50:])
            merged = {**(prev or {}), **dump(validated)}
            write_json(cdir / "creative.json", merged)
        return {"saved": True, "revision": len(revisions), "creative": merged}

    @app.post("/api/v1/jobs/{job_id}/reels/{reel_index}/rerender", dependencies=[Depends(auth_dep)])
    def rerender_reel(job_id: str, reel_index: int) -> dict[str, Any]:
        store = Store(app_root)
        cdir = _clip_dir(job_id, reel_index)
        jdir = store.path(job_id)
        src_meta = _read_json_if(jdir / "source.json")
        tr_raw = _read_json_if(jdir / "transcript.json")
        tl_raw = _read_json_if(jdir / "timeline.json")
        cr_raw = _read_json_if(cdir / "creative.json")
        if not all([src_meta, tr_raw, tl_raw, cr_raw]):
            raise HTTPException(status_code=400, detail="Missing job artifacts for re-render")
        try:
            creative = _parse_creative_dict(cr_raw)
        except (KeyError, TypeError, ValueError, ForgeError) as exc:
            raise HTTPException(
                status_code=400, detail=f"Invalid creative timeline: {exc}"
            ) from exc
        # Locate original ingested media strictly inside job directory
        media_files = [
            p
            for p in jdir.glob("source.*")
            if p.is_file() and not p.is_symlink() and p.suffix != ".json"
        ]
        if not media_files:
            raise HTTPException(status_code=400, detail="Original ingested media missing")
        media = media_files[0]
        clips_list = tl_raw.get("clips", [])
        if reel_index - 1 >= len(clips_list):
            raise HTTPException(status_code=400, detail="Clip entry missing from timeline")
        c_dict = clips_list[reel_index - 1]
        clip = Clip(
            start=int(c_dict["start"]),
            end=int(c_dict["end"]),
            score=float(c_dict.get("score", 0.0)),
            reasons=list(c_dict.get("reasons", [])),
            text=str(c_dict.get("text", "")),
        )
        tr = Transcript.parse(tr_raw, int(src_meta["duration"]))
        vp_raw = _read_json_if(cdir / "vision.json")
        vp = VisionPlan(**vp_raw) if isinstance(vp_raw, dict) and "layout" in vp_raw else None
        # Ensure we use fast working encoder
        enc = "h264_nvenc" if encoder_works("h264_nvenc") else "libx264"
        captions(
            tr,
            clip,
            cdir,
            preset_name=creative.caption_preset,
            reduced_motion=creative.reduced_motion,
            text_layers=creative.text_layers,
        )
        res = render(
            media,
            clip,
            cdir,
            creative.framing,
            enc,
            vision_plan=vp,
            creative=creative,
            verify_loudness=False,
        )
        qa_rep = run_full_qa(
            cdir / "reel.mp4",
            expected_duration_s=(clip.end - clip.start) / US,
            clip=clip,
            srt_path=cdir / "captions.srt",
            ass_path=cdir / "captions.ass",
            vision_plan=vp,
            creative=creative,
            transcript=tr,
            policy=QualityPolicy(target_lufs=creative.audio.target_lufs),
            deep_decode=True,
        )
        write_json(cdir / "quality_report.json", dump(qa_rep))
        return {"rerendered": True, "encoder": res["encoder"], "quality_report": dump(qa_rep)}

    @app.post("/api/v1/jobs/{job_id}/reels/{reel_index}/export", dependencies=[Depends(auth_dep)])
    def export_reel(job_id: str, reel_index: int, payload: ExportRequest) -> dict[str, Any]:
        cdir = _clip_dir(job_id, reel_index)
        qrep = _read_json_if(cdir / "quality_report.json") or {}
        classification = str(qrep.get("classification", "unknown"))
        needs_ack = classification in {
            "human_review_required",
            "repair_failed",
            "rejected",
            "unknown",
        }
        if needs_ack and not payload.acknowledge_warnings:
            raise HTTPException(
                status_code=409,
                detail=f"Reel classification '{classification}' requires explicit warning acknowledgement",
            )
        export_dir = app_root / "exports" / f"{job_id[:8]}-clip-{reel_index:02}"
        export_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        copied: list[str] = []
        for name in payload.include_artifacts:
            if name != "reel.mp4" and name not in ALLOWED_ARTIFACTS:
                continue
            src = safe_child(cdir, name)
            if src.is_file():
                shutil.copy2(src, export_dir / name)
                copied.append(name)
        meta = {
            "job_id": job_id,
            "reel_index": reel_index,
            "classification": classification,
            "warnings_acknowledged": bool(payload.acknowledge_warnings),
            "auto_published": False,
            "exported_files": copied,
            "export_dir": str(export_dir),
        }
        write_json(export_dir / "export_manifest.json", meta)
        return meta

    # --- Providers, Models, Hardware, Cache ---
    @app.get("/api/v1/providers", dependencies=[Depends(auth_dep)])
    async def providers_list() -> list[dict[str, Any]]:
        statuses = await list_provider_statuses()
        return [asdict(s) for s in statuses]

    @app.get("/api/v1/providers/{name}/models", dependencies=[Depends(auth_dep)])
    async def provider_models(name: str) -> list[dict[str, Any]]:
        try:
            prov = create_provider(name)
            return [asdict(m) for m in await prov.list_models()]
        except ForgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/models", dependencies=[Depends(auth_dep)])
    def models_status() -> dict[str, Any]:
        return model_registry_summary(m_root)

    @app.post("/api/v1/models/verify", dependencies=[Depends(auth_dep)])
    def models_verify(payload: ModelVerifyRequest) -> dict[str, Any]:
        try:
            return verify_model_integrity(
                Path(payload.path), expected_sha256=payload.expected_sha256
            )
        except ForgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/hardware", dependencies=[Depends(auth_dep)])
    def hardware_info(smoke: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not smoke and hw_cache["data"] is not None and (now - hw_cache["ts"]) < 15.0:
            return hw_cache["data"]
        data = format_hardware_dict(discover_hardware(run_smoke_tests=smoke))
        if not smoke:
            hw_cache["ts"] = now
            hw_cache["data"] = data
        return data

    @app.get("/api/v1/cache", dependencies=[Depends(auth_dep)])
    def cache_info() -> dict[str, Any]:
        return inspect_caches(app_root)

    @app.post("/api/v1/cache/prune", dependencies=[Depends(auth_dep)])
    def cache_prune(payload: CachePruneRequest) -> dict[str, Any]:
        max_bytes = int(payload.max_mb * 1024 * 1024) if payload.max_mb is not None else None
        return prune_caches(
            app_root,
            max_total_bytes=max_bytes,
            max_age_days=payload.max_age_days,
            dry_run=payload.dry_run,
        )

    # --- Assets ---
    @app.get("/api/v1/assets", dependencies=[Depends(auth_dep)])
    def list_assets(kind: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
        lib = AssetLibrary(app_root)
        items = lib.search(q) if q else lib.list_assets(kind=kind)
        return [asdict(a) for a in items]

    @app.post("/api/v1/assets", dependencies=[Depends(auth_dep)])
    async def upload_asset(
        file: UploadFile = File(...),
        kind: str = Form(...),
        license: str = Form(...),
        provenance: str = Form("user-provided"),
        tags: str = Form(""),
    ) -> dict[str, Any]:
        lib = AssetLibrary(app_root)
        orig = Path(file.filename or "asset.bin").name
        tmp = app_root / "assets" / f".tmp-{uuid.uuid4().hex}{Path(orig).suffix.lower()}"
        total = 0
        try:
            with tmp.open("wb") as out:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > 256 * 1024**2:
                        raise HTTPException(status_code=413, detail="Asset exceeds 256 MiB limit")
                    out.write(chunk)
            rec = lib.register(
                str(tmp),
                kind=kind,
                license_name=license,
                provenance=provenance,
                tags=[t.strip() for t in tags.split(",") if t.strip()],
            )
            return asdict(rec)
        except ForgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            tmp.unlink(missing_ok=True)

    @app.delete("/api/v1/assets/{asset_id}", dependencies=[Depends(auth_dep)])
    def delete_asset(asset_id: str) -> dict[str, Any]:
        lib = AssetLibrary(app_root)
        removed = False
        cat = lib._load()
        entry = cat.pop(asset_id, None)
        if entry:
            path = safe_child(lib.dir, str(entry["filename"]))
            path.unlink(missing_ok=True)
            lib._save(cat)
            removed = True
        if not removed:
            raise HTTPException(status_code=404, detail="Asset not found")
        return {"deleted": True, "asset_id": asset_id}

    @app.get("/api/v1/assets/{asset_id}/file", dependencies=[Depends(auth_dep)])
    def asset_file(asset_id: str):
        lib = AssetLibrary(app_root)
        cat = lib._load()
        entry = cat.get(asset_id)
        if not entry:
            raise HTTPException(status_code=404, detail="Asset not found")
        path = safe_child(lib.dir, str(entry["filename"]))
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Asset file missing")
        return FileResponse(
            path, media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        )

    # --- Feedback ---
    @app.get("/api/v1/feedback", dependencies=[Depends(auth_dep)])
    def list_feedback(job_id: str | None = None) -> list[dict[str, Any]]:
        return FeedbackStore(app_root).list_all(job_id=job_id)

    @app.post("/api/v1/feedback", dependencies=[Depends(auth_dep)])
    def create_feedback(payload: FeedbackCreateRequest) -> dict[str, Any]:
        try:
            fid = FeedbackStore(app_root).add(**payload.model_dump())
            return {"id": fid, "saved": True}
        except ForgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/feedback/export", dependencies=[Depends(auth_dep)])
    def export_feedback(fmt: str = "jsonl"):
        text = FeedbackStore(app_root).export(fmt)
        return StreamingResponse(
            iter([text]),
            media_type="application/x-ndjson" if fmt == "jsonl" else "application/json",
            headers={"Content-Disposition": f'attachment; filename="feedback.{fmt}"'},
        )

    # --- Settings (never returns or stores plaintext secrets) ---
    @app.get("/api/v1/settings", dependencies=[Depends(auth_dep)])
    def get_settings() -> dict[str, Any]:
        return asdict(load_user_config())

    @app.put("/api/v1/settings", dependencies=[Depends(auth_dep)])
    def update_settings(payload: SettingsUpdateRequest) -> dict[str, Any]:
        cur = load_user_config()
        updates = {k: v for k, v in payload.model_dump().items() if v is not None}
        updated = UserConfig(**{**asdict(cur), **updates})
        try:
            save_user_config(updated)
        except ForgeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return asdict(updated)

    # --- Optional built SPA serving with same-origin ephemeral session bootstrap ---
    if static_dir is not None and (static_dir / "index.html").is_file():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            index_html = (static_dir / "index.html").read_text(encoding="utf-8")
            injected = index_html.replace(
                "</head>",
                f'<meta name="reelforge-session" content="{token}" /></head>',
                1,
            )
            return HTMLResponse(injected)

    return app
