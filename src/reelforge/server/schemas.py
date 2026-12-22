"""Pydantic v2 request and response schemas for ReelForge Studio API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class LocalImportRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


class JobCreateRequest(BaseModel):
    project_id: str | None = None
    source_id: str | None = None
    source_path: str | None = None
    youtube_url: str | None = Field(default=None, max_length=512)
    confirm_remote_rights: bool = False
    minimum: float = Field(default=8.0, ge=1.0, le=180.0)
    maximum: float = Field(default=45.0, ge=1.0, le=180.0)
    count: int = Field(default=3, ge=1, le=20)
    topic: str = Field(default="", max_length=200)
    framing: Literal[
        "fit", "center", "smart", "face", "split_vertical", "pip", "group", "content_focus"
    ] = "smart"
    caption_preset: Literal[
        "bold_kinetic",
        "clean_minimal",
        "podcast_highlight",
        "cinematic_minimal",
        "educational_highlight",
        "documentary_clean",
        "creator_punch",
        "tech_neon",
    ] = "clean_minimal"
    profile: Literal[
        "auto",
        "podcast",
        "interview",
        "educational",
        "storytelling",
        "creator",
        "cinematic",
        "tutorial",
    ] = "auto"
    intensity: Literal["minimal", "balanced", "dynamic"] = "balanced"
    reduced_motion: bool = False
    hook_title: str = Field(default="", max_length=120)
    ranking_mode: Literal["semantic", "lexical"] = "semantic"
    encoder: Literal["auto", "libx264", "h264_nvenc"] = "auto"
    device: Literal["auto", "cpu", "cuda"] = "auto"
    model: str = Field(default="evidence/models/small.en", max_length=512)
    transcript: str | None = Field(default=None, max_length=1024)
    provider: Literal["baseline", "ollama", "compatible"] = "baseline"
    provider_url: str = Field(default="", max_length=512)
    provider_model: str = Field(default="", max_length=200)
    quality: Literal["fast", "balanced", "maximum"] = "balanced"
    fallback_policy: Literal["deterministic", "strict"] = "deterministic"
    no_director: bool = False
    director_correction: bool = False


class TimelineUpdateRequest(BaseModel):
    creative: dict
    note: str = Field(default="manual edit", max_length=200)


class ExportRequest(BaseModel):
    acknowledge_warnings: bool = False
    include_artifacts: list[str] = Field(
        default_factory=lambda: ["reel.mp4", "captions.srt", "creative.json", "quality_report.json"]
    )


class FeedbackCreateRequest(BaseModel):
    job_id: str = Field(min_length=32, max_length=32)
    candidate_idx: int = Field(ge=0)
    decision: Literal["accept", "reject"]
    preferred_start_us: int | None = None
    preferred_end_us: int | None = None
    preferred_over_idx: int | None = None
    hook_rating: int | None = Field(default=None, ge=1, le=5)
    completeness_rating: int | None = Field(default=None, ge=1, le=5)
    framing_rating: int | None = Field(default=None, ge=1, le=5)
    caption_rating: int | None = Field(default=None, ge=1, le=5)
    rejection_reason: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=1000)


class SettingsUpdateRequest(BaseModel):
    provider: Literal["baseline", "ollama", "compatible"] | None = None
    provider_url: str | None = Field(default=None, max_length=512)
    provider_model: str | None = Field(default=None, max_length=200)
    api_key_env: str | None = Field(default=None, max_length=128)
    quality: Literal["fast", "balanced", "maximum"] | None = None
    fallback_policy: Literal["deterministic", "strict"] | None = None
    default_framing: Literal["fit", "center", "smart", "face"] | None = None
    default_caption_preset: str | None = Field(default=None, max_length=64)
    default_ranking_mode: Literal["semantic", "lexical"] | None = None


class CachePruneRequest(BaseModel):
    max_mb: float | None = Field(default=None, ge=0)
    max_age_days: float | None = Field(default=None, ge=0)
    dry_run: bool = False


class ModelVerifyRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    expected_sha256: str | None = Field(default=None, max_length=64)
