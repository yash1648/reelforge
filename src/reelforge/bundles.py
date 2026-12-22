"""Per-reel export bundles and job-level manifest generation (no auto-upload)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .core import US, Clip, write_json


def _faithful_hashtags(text: str, limit: int = 5) -> list[str]:
    stop = {"with", "that", "this", "from", "your", "have", "will", "what", "when", "they", "make"}
    words = re.findall(r"[a-zA-Z]{4,}", text.lower())
    seen: list[str] = []
    for w in words:
        if w in stop or w in seen:
            continue
        seen.append(w)
        if len(seen) >= limit:
            break
    return [f"#{w}" for w in seen]


def write_reel_bundle(
    output_dir: Path,
    *,
    reel_index: int,
    clip: Clip,
    profile_name: str,
    title: str,
    description: str,
    director_decisions: dict[str, Any] | None,
    asset_provenance: list[dict[str, Any]],
    qc_report: dict[str, Any],
    quality_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write faithful per-reel bundle metadata (no fabricated clickbait claims)."""
    safe_title = title.strip() or " ".join(clip.text.split()[:9]).rstrip(".,;:")
    safe_desc = description.strip() or clip.text[:200]
    classification = (
        quality_report.get("classification", "unknown")
        if quality_report is not None
        else ("verified" if qc_report.get("passed") else "human_review_required")
    )
    bundle = {
        "schema_version": 2,
        "reel_index": reel_index,
        "profile": profile_name,
        "classification": classification,
        "quality_index": quality_report.get("quality_index") if quality_report else None,
        "artifacts": {
            "video": "reel.mp4",
            "subtitles_srt": "captions.srt",
            "subtitles_ass": "captions.ass",
            "creative_timeline": "creative.json",
            "vision_plan": "vision.json" if (output_dir / "vision.json").is_file() else None,
            "multimodal": "multimodal.json" if (output_dir / "multimodal.json").is_file() else None,
            "quality_report": "quality_report.json"
            if (output_dir / "quality_report.json").is_file()
            else None,
        },
        "source_interval_s": {
            "start": round(clip.start / US, 3),
            "end": round(clip.end / US, 3),
            "duration": round((clip.end - clip.start) / US, 3),
        },
        "ranking": {"score": clip.score, "reasons": clip.reasons},
        "publishing_metadata": {
            "title": safe_title[:90],
            "description": safe_desc[:240],
            "hashtags": _faithful_hashtags(clip.text),
            "auto_published": False,
        },
        "director_decisions": director_decisions,
        "asset_provenance": asset_provenance,
        "qc_report": qc_report,
        "quality_report": quality_report,
        "human_review_required": classification
        in {"human_review_required", "repair_failed", "rejected"},
    }
    write_json(output_dir / "bundle.json", bundle)
    return bundle


def write_job_manifest(
    job_dir: Path,
    *,
    job_id: str,
    profile_name: str,
    profile_reason: str,
    bundles: list[dict[str, Any]],
    job_qa_issues: list[str] | None = None,
) -> dict[str, Any]:
    manifest = {
        "schema_version": 2,
        "job_id": job_id,
        "profile": profile_name,
        "profile_reason": profile_reason,
        "reel_count": len(bundles),
        "job_qa_issues": list(job_qa_issues or ()),
        "reels": [
            {
                "reel_index": b["reel_index"],
                "bundle_path": f"clip-{b['reel_index']:02}/bundle.json",
                "video_path": f"clip-{b['reel_index']:02}/reel.mp4",
                "title": b["publishing_metadata"]["title"],
                "duration_s": b["source_interval_s"]["duration"],
                "qc_passed": b["qc_report"].get("passed", False),
                "classification": b.get("classification", "unknown"),
                "quality_index": b.get("quality_index"),
            }
            for b in bundles
        ],
    }
    write_json(job_dir / "manifest.json", manifest)
    return manifest
