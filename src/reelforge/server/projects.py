"""SQLite-backed project and managed source registry for ReelForge Studio."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from ..core import ForgeError


class ProjectStore:
    """Stores project metadata and strictly managed imported source files inside <root>."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.sources_dir = self.root / "studio_sources"
        self.sources_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        db_path = self.root / "studio_projects.sqlite"
        self.db = sqlite3.connect(db_path, timeout=10, check_same_thread=False)
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created REAL NOT NULL,
                updated REAL NOT NULL,
                source_id TEXT,
                job_ids TEXT NOT NULL DEFAULT '[]'
            )"""
        )
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS sources (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                original_name TEXT NOT NULL,
                managed_name TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                duration_s REAL NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                fps REAL NOT NULL,
                video_codec TEXT NOT NULL,
                audio_codec TEXT NOT NULL,
                created REAL NOT NULL
            )"""
        )
        self.db.commit()

    @staticmethod
    def _check_id(ident: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{32}", ident):
            raise ForgeError("Invalid identifier")
        return ident

    def create_project(self, name: str, description: str = "") -> dict[str, Any]:
        clean = name.strip()[:120]
        if not clean:
            raise ForgeError("Project name is required")
        ident = uuid.uuid4().hex
        now = time.time()
        self.db.execute(
            "INSERT INTO projects VALUES (?,?,?,?,?,NULL,'[]')",
            (ident, clean, description.strip()[:500], now, now),
        )
        self.db.commit()
        return self.get_project(ident)

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT * FROM projects ORDER BY updated DESC").fetchall()
        return [self._hydrate(dict(r)) for r in rows]

    def get_project(self, ident: str) -> dict[str, Any]:
        self._check_id(ident)
        row = self.db.execute("SELECT * FROM projects WHERE id=?", (ident,)).fetchone()
        if not row:
            raise ForgeError("Project not found")
        return self._hydrate(dict(row))

    def _hydrate(self, row: dict[str, Any]) -> dict[str, Any]:
        row["job_ids"] = json.loads(row.get("job_ids") or "[]")
        row["source"] = self.get_source(row["source_id"]) if row.get("source_id") else None
        return row

    def attach_job(self, project_id: str, job_id: str) -> None:
        proj = self.get_project(project_id)
        jids: list[str] = list(proj["job_ids"])
        if job_id not in jids:
            jids.insert(0, job_id)
        self.db.execute(
            "UPDATE projects SET job_ids=?, updated=? WHERE id=?",
            (json.dumps(jids[:100]), time.time(), project_id),
        )
        self.db.commit()

    def register_source(
        self,
        project_id: str,
        *,
        original_name: str,
        managed_name: str,
        sha256: str,
        size_bytes: int,
        meta: dict[str, Any],
    ) -> dict[str, Any]:
        self.get_project(project_id)
        sid = uuid.uuid4().hex
        video = meta.get("video", {})
        audio = meta.get("audio", {})
        fps_raw = str(video.get("r_frame_rate", "30/1"))
        try:
            num, den = fps_raw.split("/")
            fps = round(float(num) / max(1.0, float(den)), 3)
        except (ValueError, ZeroDivisionError):
            fps = 30.0
        now = time.time()
        self.db.execute(
            "INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid,
                project_id,
                original_name[:180],
                managed_name,
                sha256,
                size_bytes,
                round(float(meta["duration"]) / 1_000_000, 3),
                int(video.get("width", 0)),
                int(video.get("height", 0)),
                fps,
                str(video.get("codec_name", "")),
                str(audio.get("codec_name", "")),
                now,
            ),
        )
        self.db.execute(
            "UPDATE projects SET source_id=?, updated=? WHERE id=?",
            (sid, now, project_id),
        )
        self.db.commit()
        return self.get_source(sid)

    def get_source(self, source_id: str) -> dict[str, Any]:
        self._check_id(source_id)
        row = self.db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            raise ForgeError("Source not found")
        return dict(row)

    def source_path(self, source_id: str) -> Path:
        src = self.get_source(source_id)
        managed = str(src["managed_name"])
        if "/" in managed or "\\" in managed or ".." in managed:
            raise ForgeError("Invalid managed source path")
        path = self.sources_dir / managed
        if path.is_symlink() or path.resolve().parent != self.sources_dir:
            raise ForgeError("Managed source escaped root")
        if not path.is_file():
            raise ForgeError("Managed source file missing")
        return path

    def delete_project(self, ident: str) -> dict[str, Any]:
        """Delete project row and ONLY its managed copies inside studio_sources/."""
        self.get_project(ident)
        srcs = self.db.execute("SELECT managed_name FROM sources WHERE project_id=?", (ident,))
        removed_files = 0
        for row in srcs.fetchall():
            name = str(row["managed_name"])
            if "/" in name or "\\" in name or ".." in name:
                continue
            target = self.sources_dir / name
            if not target.is_symlink() and target.is_file():
                try:
                    if target.resolve().parent == self.sources_dir:
                        target.unlink(missing_ok=True)
                        removed_files += 1
                except OSError:
                    pass
        self.db.execute("DELETE FROM sources WHERE project_id=?", (ident,))
        self.db.execute("DELETE FROM projects WHERE id=?", (ident,))
        self.db.commit()
        return {"deleted": True, "id": ident, "removed_managed_sources": removed_files}
