"""Bounded deterministic self-repair engine operating strictly on validated timeline objects."""

from __future__ import annotations

from dataclasses import replace

from .creative import AudioTreatment, CreativeTimeline, TransitionEvent
from .qa import QualityFinding, RepairAction


def plan_repairs(
    findings: list[QualityFinding],
    creative: CreativeTimeline,
) -> tuple[CreativeTimeline, list[RepairAction]]:
    """Propose bounded deterministic repairs for supported QA findings."""
    actions: list[RepairAction] = []
    new_creative = creative
    audio_adjusted = False

    for f in findings:
        if f.status != "failed":
            continue
        if f.check_id in {"audio_true_peak", "audio_lufs"} and not audio_adjusted:
            audio_adjusted = True
            new_audio = replace(
                new_creative.audio,
                compress=True,
                true_peak_dbtp=max(-3.0, new_creative.audio.true_peak_dbtp - 0.5),
            )
            new_creative = replace(new_creative, audio=new_audio)
            actions.append(
                RepairAction(
                    "audio",
                    "lower_true_peak_headroom",
                    f"Triggered by {f.check_id}: {f.measured}",
                    {"true_peak_dbtp": new_audio.true_peak_dbtp},
                )
            )
        elif f.check_id == "vis_speaker_cropped":
            new_creative = replace(new_creative, framing="split_vertical")
            actions.append(
                RepairAction(
                    "framing",
                    "switch_to_split_vertical",
                    "Wide two-shot cropped second speaker",
                )
            )
        elif f.check_id in {"vis_jitter", "vis_fast_pan"}:
            new_creative = replace(new_creative, framing="fit")
            actions.append(
                RepairAction("framing", "switch_to_fit", f"Stabilized crop after {f.check_id}")
            )
        elif f.check_id == "cr_zoom_conflict":
            kept = [ef for ef in new_creative.effects if ef.kind != "punch_in"]
            new_creative = replace(new_creative, effects=kept)
            actions.append(
                RepairAction("effects", "remove_punch_in", "Conflicted with multi-panel/fit layout")
            )
        elif f.check_id == "cr_excess_effects":
            kept = new_creative.effects[:3]
            new_creative = replace(new_creative, effects=kept)
            actions.append(RepairAction("effects", "trim_effects", "Capped creative effects to 3"))
        elif f.check_id == "cap_reading_speed":
            new_creative = replace(
                new_creative, caption_preset="clean_minimal", reduced_motion=True
            )
            actions.append(
                RepairAction(
                    "captions",
                    "simplify_preset_reduced_motion",
                    "High reading speed detected",
                )
            )
        elif f.check_id == "tech_black_frames":
            new_creative = replace(
                new_creative,
                transition_in=TransitionEvent("hard_cut", 0),
                transition_out=TransitionEvent("hard_cut", 0),
            )
            actions.append(
                RepairAction(
                    "transitions", "replace_fade_with_hard_cut", "Unexpected black frames detected"
                )
            )

    if not actions:
        return creative, []
    # Deduplicate audio repair sanity
    if not isinstance(new_creative.audio, AudioTreatment):
        return creative, []
    return new_creative, actions
