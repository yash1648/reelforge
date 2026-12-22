"""Intelligent effect scheduler enforcing budgets, cooldowns, and anti-clutter constraints."""

from __future__ import annotations

from dataclasses import dataclass, field

from .creative import EffectEvent, GraphicLayer, OverlayLayer, TextLayer


@dataclass(frozen=True)
class ScheduleReport:
    accepted_effects: list[EffectEvent] = field(default_factory=list)
    rejected_effects: list[str] = field(default_factory=list)
    accepted_overlays: list[OverlayLayer] = field(default_factory=list)
    rejected_overlays: list[str] = field(default_factory=list)
    accepted_text: list[TextLayer] = field(default_factory=list)
    accepted_graphics: list[GraphicLayer] = field(default_factory=list)


def schedule_effects(
    *,
    duration_us: int,
    intensity: str,
    max_effects: int,
    proposed_effects: list[EffectEvent],
    proposed_overlays: list[OverlayLayer],
    proposed_text: list[TextLayer],
    proposed_graphics: list[GraphicLayer],
    cooldown_us: int = 2_000_000,
) -> ScheduleReport:
    """Apply cooldowns, overlap guards, and intensity-aware budgets."""
    budget = {"minimal": 1, "balanced": max_effects, "dynamic": max_effects + 1}.get(
        intensity, max_effects
    )
    accepted_fx: list[EffectEvent] = []
    rejected_fx: list[str] = []
    last_punch_end = -cooldown_us

    for ef in proposed_effects:
        if len(accepted_fx) >= budget:
            rejected_fx.append(f"{ef.kind}:exceeded_budget({budget})")
            continue
        if ef.start_us < 0 or ef.end_us > duration_us or ef.end_us <= ef.start_us:
            rejected_fx.append(f"{ef.kind}:invalid_bounds")
            continue
        if ef.kind in {"punch_in", "subtle_zoom_out"}:
            if ef.start_us - last_punch_end < cooldown_us:
                rejected_fx.append(f"{ef.kind}:cooldown_violation")
                continue
            last_punch_end = ef.end_us
        accepted_fx.append(ef)

    accepted_ov: list[OverlayLayer] = []
    rejected_ov: list[str] = []
    used_assets: dict[str, int] = {}
    for ov in proposed_overlays:
        if used_assets.get(ov.asset_id, 0) >= 2:
            rejected_ov.append(f"{ov.asset_id}:repetition_limit")
            continue
        # Prevent overlapping B-roll overlays
        if any(
            not (ov.end_us <= prev.start_us or ov.start_us >= prev.end_us) for prev in accepted_ov
        ):
            rejected_ov.append(f"{ov.asset_id}:overlap")
            continue
        used_assets[ov.asset_id] = used_assets.get(ov.asset_id, 0) + 1
        accepted_ov.append(ov)

    return ScheduleReport(
        accepted_effects=accepted_fx,
        rejected_effects=rejected_fx,
        accepted_overlays=accepted_ov,
        rejected_overlays=rejected_ov,
        accepted_text=list(proposed_text),
        accepted_graphics=list(proposed_graphics),
    )
