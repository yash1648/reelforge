"""SQLite lifecycle with explicit interrupted-job restart, immutable job directories."""

import json
import re
import sqlite3
import time
import uuid
from pathlib import Path

from .core import ForgeError


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(self.root / "jobs.sqlite", timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=10000")
        mode = self.db.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "wal":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, state TEXT, stage TEXT, created REAL, updated REAL,
            cancel INTEGER DEFAULT 0, error TEXT, config TEXT)""")
        self.db.commit()

    def create(self, config: dict) -> str:
        ident = uuid.uuid4().hex
        self.path(ident).mkdir(mode=0o700)
        now = time.time()
        self.db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,0,NULL,?)",
            (ident, "running", "ingest", now, now, json.dumps(config)),
        )
        self.db.commit()
        return ident

    def path(self, ident: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", ident):
            raise ForgeError("Invalid job ID")
        path = self.root / ident
        if path.is_symlink() or path.resolve().parent != self.root:
            raise ForgeError("Unsafe artifact path")
        return path

    def get(self, ident: str) -> dict:
        self.path(ident)
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (ident,)).fetchone()
        if not row:
            raise ForgeError("Unknown job")
        return dict(row)

    def update(self, ident: str, state: str, stage: str, error: str | None = None) -> None:
        self.db.execute(
            "UPDATE jobs SET state=?,stage=?,updated=?,error=? WHERE id=?",
            (state, stage, time.time(), error, ident),
        )
        self.db.commit()

    def cancelled(self, ident: str) -> bool:
        return bool(self.get(ident)["cancel"])

    def cancel(self, ident: str) -> None:
        self.get(ident)
        self.db.execute("UPDATE jobs SET cancel=1 WHERE id=?", (ident,))
        self.db.commit()

    def jobs(self) -> list[dict]:
        return [dict(row) for row in self.db.execute("SELECT * FROM jobs ORDER BY created DESC")]
