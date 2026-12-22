"""Context compression for LLM directors and content-addressed inference caching."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .core import US, Clip, Transcript, write_json
from .semantic import segment_sentences
from .vision import VisionPlan

PROMPT_VERSION = "director-prompt-v2"
SCHEMA_VERSION = "director-schema-v2"


@dataclass(frozen=True)
class ContentIntelligencePackage:
    source_duration_s: float
    source_width: int
    source_height: int
    language: str
    topic: str
    candidates: list[dict[str, Any]]
    segments_summary: list[dict[str, Any]]
    vision_summaries: list[dict[str, Any]]
    warnings: list[str]
    char_count: int


def build_intelligence_package(
    *,
    meta: dict[str, Any],
    transcript: Transcript,
    clips: list[Clip],
    vision_plans: list[VisionPlan | None],
    topic: str,
    max_chars: int = 12000,
) -> ContentIntelligencePackage:
    """Build a bounded, context-preserving intelligence package for AI selection/direction."""
    units = segment_sentences(transcript)
    cand_items: list[dict[str, Any]] = []
    for idx, clip in enumerate(clips):
        # Find surrounding ±1 sentence context without resending entire raw transcript.
        overlapping_segs = [
            s_idx
            for s_idx, seg in enumerate(transcript.segments)
            if seg.end > clip.start and seg.start < clip.end
        ]
        ctx_before = ""
        ctx_after = ""
        for u_idx, u in enumerate(units):
            if u.end <= clip.start:
                ctx_before = u.text[:160]
            elif u.start >= clip.end and not ctx_after:
                ctx_after = u.text[:160]
                break
            elif u_idx > 0 and u.start >= clip.start and not ctx_before:
                ctx_before = units[u_idx - 1].text[:160]

        cand_items.append(
            {
                "candidate_id": idx,
                "start_s": round(clip.start / US, 3),
                "end_s": round(clip.end / US, 3),
                "duration_s": round((clip.end - clip.start) / US, 3),
                "baseline_score": clip.score,
                "reasons": clip.reasons,
                "text": clip.text[:700],
                "context_before": ctx_before,
                "context_after": ctx_after,
                "evidence_segment_indices": overlapping_segs,
            }
        )

    vis_items: list[dict[str, Any]] = []
    for idx, vp in enumerate(vision_plans):
        if vp is None:
            vis_items.append({"candidate_id": idx, "layout_suitability": "unknown"})
        else:
            vis_items.append(
                {
                    "candidate_id": idx,
                    "recommended_layout": vp.layout,
                    "scene_cuts_s": vp.scene_cuts_s,
                    "tracks_observed": vp.tracks_observed,
                    "no_face_ratio": round(vp.no_face_samples / max(1, vp.total_samples), 2),
                    "wide_multi_face_ratio": round(
                        vp.multi_face_wide_samples / max(1, vp.total_samples), 2
                    ),
                }
            )

    # Compact indexed segment list for evidence citation
    seg_summary: list[dict[str, Any]] = []
    budget_left = max(1000, max_chars - len(json.dumps(cand_items)) - len(json.dumps(vis_items)))
    for s_idx, seg in enumerate(transcript.segments):
        entry = {
            "idx": s_idx,
            "start_s": round(seg.start / US, 3),
            "end_s": round(seg.end / US, 3),
            "text": seg.text[:180],
        }
        encoded = json.dumps(entry)
        if budget_left - len(encoded) < 0:
            break
        seg_summary.append(entry)
        budget_left -= len(encoded)

    pkg = ContentIntelligencePackage(
        source_duration_s=round(meta["duration"] / US, 3),
        source_width=int(meta["video"]["width"]),
        source_height=int(meta["video"]["height"]),
        language=transcript.language,
        topic=topic[:200],
        candidates=cand_items,
        segments_summary=seg_summary,
        vision_summaries=vis_items,
        warnings=list(transcript.warnings)[:10],
        char_count=0,
    )
    serialized = json.dumps(asdict(pkg), ensure_ascii=False)
    return ContentIntelligencePackage(
        source_duration_s=pkg.source_duration_s,
        source_width=pkg.source_width,
        source_height=pkg.source_height,
        language=pkg.language,
        topic=pkg.topic,
        candidates=pkg.candidates,
        segments_summary=pkg.segments_summary,
        vision_summaries=pkg.vision_summaries,
        warnings=pkg.warnings,
        char_count=len(serialized),
    )


class InferenceCache:
    """Content-addressed cache for structured AI director/ranking responses."""

    MAX_ENTRY_BYTES = 2_000_000

    def __init__(self, root: Path) -> None:
        self.dir = root / "inference_cache"
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.dir, 0o700)
        except OSError:
            pass
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(
        *,
        provider: str,
        model: str,
        quality: str,
        payload: dict[str, Any],
        endpoint: str = "",
    ) -> str:
        raw = json.dumps(
            {
                "provider": provider,
                "endpoint": endpoint,
                "model": model,
                "prompt_version": PROMPT_VERSION,
                "schema_version": SCHEMA_VERSION,
                "quality": quality,
                "payload": payload,
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
        return hashlib.sha256(raw).hexdigest()

    def _safe_path(self, cache_key: str) -> Path | None:
        if len(cache_key) != 64 or not all(c in "0123456789abcdef" for c in cache_key):
            return None
        path = self.dir / f"{cache_key}.json"
        if path.is_symlink():
            return None
        try:
            if path.resolve().parent != self.dir.resolve():
                return None
        except OSError:
            return None
        return path

    def get(self, cache_key: str) -> dict[str, Any] | None:
        path = self._safe_path(cache_key)
        if path is None or not path.is_file():
            self.misses += 1
            return None
        try:
            if path.stat().st_size > self.MAX_ENTRY_BYTES:
                self.misses += 1
                return None
            data = json.loads(path.read_text())
            if isinstance(data, dict):
                self.hits += 1
                return data
        except (OSError, ValueError):
            pass
        self.misses += 1
        return None

    def put(self, cache_key: str, value: dict[str, Any]) -> None:
        path = self._safe_path(cache_key)
        if path is None:
            return
        tmp = self.dir / f"{cache_key}.{uuid.uuid4().hex[:12]}.tmp"
        write_json(tmp, value)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)

    def invalidate(self, cache_key: str) -> bool:
        path = self._safe_path(cache_key)
        if path is not None and path.is_file():
            path.unlink(missing_ok=True)
            return True
        return False

    def clear(self) -> int:
        removed = 0
        for item in self.dir.glob("*.json"):
            if not item.is_symlink():
                item.unlink(missing_ok=True)
                removed += 1
        return removed
