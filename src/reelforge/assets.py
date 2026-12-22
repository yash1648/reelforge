"""Safe local asset & B-roll library with provenance, SHA-256 hashes, and path hardening."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .core import ForgeError, write_json
from .media import input_args
from .process import run

ASSET_TYPES = frozenset({"image", "video", "music", "sfx"})
ALLOWED_EXTS: dict[str, frozenset[str]] = {
    "image": frozenset({".png", ".jpg", ".jpeg", ".webp"}),
    "video": frozenset({".mp4", ".mov", ".mkv", ".webm"}),
    "music": frozenset({".mp3", ".wav", ".flac", ".ogg", ".m4a"}),
    "sfx": frozenset({".wav", ".mp3", ".ogg", ".flac"}),
}


@dataclass(frozen=True)
class AssetRecord:
    asset_id: str
    kind: str  # image, video, music, sfx
    filename: str
    sha256: str
    size_bytes: int
    license: str
    provenance: str
    tags: list[str]
    duration_s: float | None = None
    width: int | None = None
    height: int | None = None


class AssetLibrary:
    """Single-user local asset catalog strictly confining files inside <root>/assets."""

    def __init__(self, root: Path) -> None:
        self.dir = root.resolve() / "assets"
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.catalog_path = self.dir / "catalog.json"

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.catalog_path.is_file() or self.catalog_path.is_symlink():
            return {}
        try:
            data = json.loads(self.catalog_path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, catalog: dict[str, dict[str, Any]]) -> None:
        write_json(self.catalog_path, catalog)
        try:
            os.chmod(self.catalog_path, 0o600)
        except OSError:
            pass

    def register(
        self,
        source_path: str,
        *,
        kind: str,
        license_name: str,
        provenance: str = "user-provided",
        tags: list[str] | None = None,
        asset_id: str | None = None,
    ) -> AssetRecord:
        if kind not in ASSET_TYPES:
            raise ForgeError(f"Unsupported asset kind: {kind}")
        if not license_name.strip():
            raise ForgeError("Asset license metadata is required")
        src = Path(source_path).expanduser().resolve(strict=True)
        if not src.is_file() or src.is_symlink():
            raise ForgeError("Asset source must be a regular non-symlink file")
        ext = src.suffix.lower()
        if ext not in ALLOWED_EXTS[kind]:
            raise ForgeError(f"Unsupported extension '{ext}' for {kind} asset")
        if src.stat().st_size > 256 * 1024**2:
            raise ForgeError("Asset exceeds 256 MiB limit")

        aid = asset_id or uuid.uuid4().hex[:12]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", aid):
            raise ForgeError("Invalid asset_id")

        dest = self.dir / f"{aid}{ext}"
        if dest.resolve().parent != self.dir:
            raise ForgeError("Asset destination escapes library root")
        shutil.copy2(src, dest)
        os.chmod(dest, 0o600)

        sha = hashlib.sha256()
        with dest.open("rb") as f:
            while chunk := f.read(1024**2):
                sha.update(chunk)

        dur_s: float | None = None
        width: int | None = None
        height: int | None = None
        if kind in {"video", "music", "sfx"}:
            raw = run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    *input_args(dest),
                    "-show_format",
                    "-show_streams",
                    "-of",
                    "json",
                ],
                timeout=20,
            )
            data = json.loads(raw)
            dur_s = round(float(data.get("format", {}).get("duration", 0.0)), 3)
            for s in data.get("streams", []):
                if s.get("codec_type") == "video":
                    width = int(s["width"])
                    height = int(s["height"])
                    break

        rec = AssetRecord(
            asset_id=aid,
            kind=kind,
            filename=dest.name,
            sha256=sha.hexdigest(),
            size_bytes=dest.stat().st_size,
            license=license_name.strip()[:80],
            provenance=provenance.strip()[:120],
            tags=[t.strip().lower()[:32] for t in (tags or []) if t.strip()][:12],
            duration_s=dur_s,
            width=width,
            height=height,
        )
        cat = self._load()
        cat[aid] = asdict(rec)
        self._save(cat)
        return rec

    def resolve(self, asset_id: str) -> tuple[AssetRecord, Path]:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", asset_id):
            raise ForgeError("Invalid asset_id")
        cat = self._load()
        raw = cat.get(asset_id)
        if not raw:
            raise ForgeError(f"Unknown asset_id: {asset_id}")
        rec = AssetRecord(**raw)
        path = self.dir / rec.filename
        if path.is_symlink() or path.resolve().parent != self.dir or not path.is_file():
            raise ForgeError("Asset file missing or unsafe")
        return rec, path

    def list_assets(self, kind: str | None = None) -> list[AssetRecord]:
        cat = self._load()
        records = [AssetRecord(**v) for v in cat.values()]
        if kind:
            records = [r for r in records if r.kind == kind]
        return records

    def search(self, query: str) -> list[AssetRecord]:
        q_tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
        if not q_tokens:
            return self.list_assets()
        scored: list[tuple[int, AssetRecord]] = []
        for rec in self.list_assets():
            hay = set(
                re.findall(r"[a-z0-9]+", " ".join([rec.asset_id, rec.kind, *rec.tags]).lower())
            )
            overlap = len(q_tokens & hay)
            if overlap > 0:
                scored.append((overlap, rec))
        scored.sort(key=lambda pair: (-pair[0], pair[1].asset_id))
        return [r for _, r in scored]
