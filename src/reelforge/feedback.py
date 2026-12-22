"""Local schema-versioned human feedback store for ranking calibration and review queues."""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from .core import ForgeError

FEEDBACK_SCHEMA_VERSION = 1


class FeedbackStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        db_path = self.root / "feedback.sqlite"
        self.db = sqlite3.connect(db_path, timeout=10)
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS feedback (
                id TEXT PRIMARY KEY,
                schema_version INTEGER NOT NULL,
                created REAL NOT NULL,
                job_id TEXT NOT NULL,
                candidate_idx INTEGER NOT NULL,
                decision TEXT NOT NULL,
                preferred_start_us INTEGER,
                preferred_end_us INTEGER,
                preferred_over_idx INTEGER,
                hook_rating INTEGER,
                completeness_rating INTEGER,
                framing_rating INTEGER,
                caption_rating INTEGER,
                rejection_reason TEXT,
                notes TEXT
            )"""
        )
        self.db.commit()

    def add(
        self,
        *,
        job_id: str,
        candidate_idx: int,
        decision: str,
        preferred_start_us: int | None = None,
        preferred_end_us: int | None = None,
        preferred_over_idx: int | None = None,
        hook_rating: int | None = None,
        completeness_rating: int | None = None,
        framing_rating: int | None = None,
        caption_rating: int | None = None,
        rejection_reason: str = "",
        notes: str = "",
    ) -> str:
        if decision not in {"accept", "reject"}:
            raise ForgeError("Feedback decision must be 'accept' or 'reject'")
        if candidate_idx < 0:
            raise ForgeError("candidate_idx must be >= 0")
        for r_name, r_val in (
            ("hook_rating", hook_rating),
            ("completeness_rating", completeness_rating),
            ("framing_rating", framing_rating),
            ("caption_rating", caption_rating),
        ):
            if r_val is not None and not (1 <= r_val <= 5):
                raise ForgeError(f"{r_name} must be between 1 and 5")
        if (
            preferred_start_us is not None
            and preferred_end_us is not None
            and not (0 <= preferred_start_us < preferred_end_us)
        ):
            raise ForgeError("Invalid preferred clip boundaries")

        ident = uuid.uuid4().hex
        self.db.execute(
            """INSERT INTO feedback VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ident,
                FEEDBACK_SCHEMA_VERSION,
                time.time(),
                job_id,
                candidate_idx,
                decision,
                preferred_start_us,
                preferred_end_us,
                preferred_over_idx,
                hook_rating,
                completeness_rating,
                framing_rating,
                caption_rating,
                rejection_reason[:240],
                notes[:1000],
            ),
        )
        self.db.commit()
        return ident

    def list_all(self, job_id: str | None = None) -> list[dict[str, Any]]:
        if job_id:
            rows = self.db.execute(
                "SELECT * FROM feedback WHERE job_id=? ORDER BY created DESC", (job_id,)
            )
        else:
            rows = self.db.execute("SELECT * FROM feedback ORDER BY created DESC")
        return [dict(r) for r in rows]

    def export(self, fmt: str = "jsonl") -> str:
        records = self.list_all()
        if fmt == "json":
            return json.dumps(records, indent=2, ensure_ascii=False)
        if fmt == "jsonl":
            return "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
        raise ForgeError(f"Unsupported export format: {fmt}")
