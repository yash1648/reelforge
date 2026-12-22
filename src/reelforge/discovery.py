"""Candidate discovery: semantic highlight intelligence with lexical baseline."""

import re
from pathlib import Path

from .core import US, Clip, ForgeError, Transcript, frame_time
from .semantic import semantic_candidates


def lexical_candidates(
    transcript: Transcript,
    duration: int,
    minimum: float = 15,
    maximum: float = 60,
    count: int = 3,
    topic: str = "",
) -> list[Clip]:
    if not 1 <= minimum <= maximum <= 180 or not 1 <= count <= 20:
        raise ValueError("Require 1 <= min <= max <= 180 and 1 <= count <= 20")
    # Split at actual aligned sentence boundaries; unaligned segments remain intact.
    units = []
    for s in transcript.segments:
        if s.words:
            group = []
            for w in s.words:
                group.append(w)
                if re.search(r'[.!?]["\u201d\u2019]?$', w.text):
                    units.append((group[0].start, w.end, " ".join(x.text for x in group)))
                    group = []
            if group:
                units.append((group[0].start, group[-1].end, " ".join(x.text for x in group)))
        else:
            units.append((s.start, s.end, s.text))
    ranked = []
    keywords = set(re.findall(r"\w+", topic.lower()))
    for i, (start, _, _) in enumerate(units):
        texts = []
        speech = 0
        for j in range(i, len(units)):
            a, end, text = units[j]
            if j > i and a - units[j - 1][1] > 2 * US:
                break
            texts.append(text)
            speech += end - a
            left = frame_time(max(0, start - 120000))
            right = min(frame_time(duration), frame_time(end + 180000, up=True))
            length = (right - left) / US
            if length > maximum:
                break
            if length < minimum:
                continue
            combined = " ".join(texts)
            complete = bool(re.search(r'[.!?]["\u201d\u2019]?$', combined))
            if not complete:
                continue
            hook = bool(
                re.search(
                    r"\b(why|how|secret|mistake|imagine|because|here)\b", texts[0], re.IGNORECASE
                )
            )
            relevance = len(keywords & set(re.findall(r"\w+", combined.lower()))) / max(
                1, len(keywords)
            )
            context_penalty = bool(
                re.match(r"^(and|but|so|it|they|this|that)\b", combined, re.IGNORECASE)
            )
            density = min(1, speech / (right - left))
            score = round(2 + hook + relevance * 2 + density - context_penalty, 4)
            reasons = [
                "sentence ending",
                f"speech density {density:.2f}",
                f"lexical relevance {relevance:.2f}",
            ]
            if hook:
                reasons.append("heuristic hook")
            if context_penalty:
                reasons.append("context-dependent opening penalty")
            ranked.append(Clip(left, right, score, reasons, combined))
    selected: list[Clip] = []
    for clip in sorted(ranked, key=lambda c: (-c.score, c.start, c.end)):
        if all(
            max(0, min(clip.end, x.end) - max(clip.start, x.start))
            / min(clip.end - clip.start, x.end - x.start)
            < 0.5
            for x in selected
        ):
            selected.append(clip)
        if len(selected) == count:
            break
    return selected


def candidates(
    transcript: Transcript,
    duration: int,
    minimum: float = 15,
    maximum: float = 60,
    count: int = 3,
    topic: str = "",
    mode: str = "semantic",
    embed_model: Path | None = None,
    *,
    embed_cache=None,
    audio_features_fn=None,
    weights=None,
    shortlist_cap: int | None = None,
) -> list[Clip]:
    """Select ranked clip candidates using semantic or lexical mode."""
    if mode == "semantic":
        return semantic_candidates(
            transcript,
            duration,
            minimum=minimum,
            maximum=maximum,
            count=count,
            topic=topic,
            embed_model=embed_model,
            embed_cache=embed_cache,
            audio_features_fn=audio_features_fn,
            weights=weights,
            shortlist_cap=shortlist_cap,
        )
    if mode == "lexical":
        return lexical_candidates(
            transcript,
            duration,
            minimum=minimum,
            maximum=maximum,
            count=count,
            topic=topic,
        )
    raise ForgeError(f"Unsupported ranking mode: {mode}")
