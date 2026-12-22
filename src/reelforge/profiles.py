"""Content-aware editing profiles and explainable automatic profile classification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .core import ForgeError, Transcript
from .narrative import EditorialWeights


@dataclass(frozen=True)
class EditingProfile:
    name: str
    min_duration_s: float
    max_duration_s: float
    caption_preset: str
    editing_intensity: str  # minimal, balanced, dynamic
    preferred_framing: str
    max_effects_per_clip: int
    transition_in: str
    transition_out: str
    target_lufs: float
    broll_enabled: bool
    weights: EditorialWeights
    description: str


PROFILES: dict[str, EditingProfile] = {
    "podcast": EditingProfile(
        name="podcast",
        min_duration_s=18.0,
        max_duration_s=60.0,
        caption_preset="podcast_highlight",
        editing_intensity="balanced",
        preferred_framing="smart",
        max_effects_per_clip=2,
        transition_in="hard_cut",
        transition_out="hard_cut",
        target_lufs=-16.0,
        broll_enabled=True,
        weights=EditorialWeights(hook_strength=1.0, narrative_completeness=1.1, payoff_quality=0.9),
        description="Conversational clarity, stable speaker framing, -16 LUFS.",
    ),
    "interview": EditingProfile(
        name="interview",
        min_duration_s=15.0,
        max_duration_s=55.0,
        caption_preset="podcast_highlight",
        editing_intensity="balanced",
        preferred_framing="split_vertical",
        max_effects_per_clip=2,
        transition_in="hard_cut",
        transition_out="hard_cut",
        target_lufs=-16.0,
        broll_enabled=False,
        weights=EditorialWeights(hook_strength=1.1, narrative_completeness=1.0, payoff_quality=1.0),
        description="Two-speaker preservation with split_vertical or smart fit.",
    ),
    "educational": EditingProfile(
        name="educational",
        min_duration_s=15.0,
        max_duration_s=60.0,
        caption_preset="educational_highlight",
        editing_intensity="balanced",
        preferred_framing="fit",
        max_effects_per_clip=3,
        transition_in="hard_cut",
        transition_out="hard_cut",
        target_lufs=-14.0,
        broll_enabled=True,
        weights=EditorialWeights(info_density=1.2, narrative_completeness=1.1, payoff_quality=0.9),
        description="Preserves slides/diagrams, crisp educational pill captions.",
    ),
    "storytelling": EditingProfile(
        name="storytelling",
        min_duration_s=20.0,
        max_duration_s=60.0,
        caption_preset="documentary_clean",
        editing_intensity="minimal",
        preferred_framing="smart",
        max_effects_per_clip=2,
        transition_in="fade_black",
        transition_out="fade_black",
        target_lufs=-14.0,
        broll_enabled=True,
        weights=EditorialWeights(narrative_completeness=1.2, payoff_quality=1.1, hook_strength=0.9),
        description="Unobtrusive pacing with narrative arc preservation.",
    ),
    "creator": EditingProfile(
        name="creator",
        min_duration_s=10.0,
        max_duration_s=45.0,
        caption_preset="creator_punch",
        editing_intensity="dynamic",
        preferred_framing="face",
        max_effects_per_clip=4,
        transition_in="fade_black",
        transition_out="fade_black",
        target_lufs=-14.0,
        broll_enabled=True,
        weights=EditorialWeights(hook_strength=1.35, info_density=1.0, payoff_quality=0.9),
        description="Fast hook-driven pacing with uppercase kinetic bounce captions.",
    ),
    "cinematic": EditingProfile(
        name="cinematic",
        min_duration_s=15.0,
        max_duration_s=60.0,
        caption_preset="cinematic_minimal",
        editing_intensity="minimal",
        preferred_framing="fit",
        max_effects_per_clip=2,
        transition_in="fade_black",
        transition_out="fade_black",
        target_lufs=-16.0,
        broll_enabled=True,
        weights=EditorialWeights(payoff_quality=1.1, narrative_completeness=1.1, hook_strength=0.8),
        description="Clean wide-tracked typography with restrained vignette.",
    ),
    "tutorial": EditingProfile(
        name="tutorial",
        min_duration_s=15.0,
        max_duration_s=60.0,
        caption_preset="tech_neon",
        editing_intensity="balanced",
        preferred_framing="fit",
        max_effects_per_clip=3,
        transition_in="hard_cut",
        transition_out="hard_cut",
        target_lufs=-14.0,
        broll_enabled=True,
        weights=EditorialWeights(info_density=1.3, narrative_completeness=1.1, hook_strength=1.0),
        description="Technical/step-by-step clarity with content preservation.",
    ),
}


def classify_content_profile(
    transcript: Transcript, vision_plans: list[Any] | None = None
) -> tuple[EditingProfile, str]:
    """Explainably classify source content into an EditingProfile without stereotypes."""
    text = " ".join(s.text for s in transcript.segments).lower()
    words = re.findall(r"[a-z0-9']+", text)

    wide_two_shots = 0
    no_face_high_sal = 0
    for vp in vision_plans or ():
        if vp is None:
            continue
        tot = max(1, vp.total_samples)
        if vp.multi_face_wide_samples / tot > 0.45:
            wide_two_shots += 1
        if vp.no_face_samples / tot > 0.65 and vp.content_saliency > 0.35:
            no_face_high_sal += 1

    if wide_two_shots > 0:
        return PROFILES["interview"], "Wide two-shot faces detected across candidates"

    tech_hits = sum(
        1
        for w in words
        if w
        in {
            "code",
            "api",
            "python",
            "step",
            "install",
            "timeline",
            "microseconds",
            "tutorial",
            "algorithm",
        }
    )
    edu_hits = sum(
        1
        for w in words
        if w
        in {
            "explain",
            "learn",
            "understand",
            "example",
            "problem",
            "solution",
            "because",
            "therefore",
        }
    )
    story_hits = sum(
        1 for w in words if w in {"story", "imagine", "remember", "years", "journey", "happened"}
    )

    if no_face_high_sal > 0 or tech_hits >= 3:
        return PROFILES[
            "tutorial"
        ], f"Technical/slide signals (tech_hits={tech_hits}, slides={no_face_high_sal})"
    if edu_hits >= 3:
        return PROFILES["educational"], f"Educational discourse markers (edu_hits={edu_hits})"
    if story_hits >= 2:
        return PROFILES["storytelling"], f"Narrative storytelling markers (story_hits={story_hits})"
    if len(words) > 120:
        return PROFILES["podcast"], f"Extended spoken content ({len(words)} words)"
    return PROFILES["creator"], "Default concise spoken clip profile"


def resolve_profile(
    profile_name: str, transcript: Transcript, vision_plans: list[Any] | None = None
) -> tuple[EditingProfile, str]:
    norm = (profile_name or "auto").lower()
    if norm == "auto":
        return classify_content_profile(transcript, vision_plans)
    if norm in PROFILES:
        return PROFILES[norm], f"Explicit user profile '{norm}'"
    raise ForgeError(f"Unsupported editing profile: {profile_name}")
