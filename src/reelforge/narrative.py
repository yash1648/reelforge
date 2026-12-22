"""Structured narrative structure, hook classification, and configurable editorial scoring."""

from __future__ import annotations

import re
from dataclasses import dataclass

_HOOK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "question",
        re.compile(r"(\?$|^(why|how|what|when|who|where|do|does|did|is|are|can)\b)", re.IGNORECASE),
    ),
    (
        "surprising_fact",
        re.compile(
            r"\b(actually|surprisingly|nobody\s+tells|most\s+people\s+(?:think|miss|don't)|"
            r"secret|turns\s+out|counterintuitive|hidden\s+reason|the\s+truth\s+is)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "problem",
        re.compile(
            r"\b(mistake|problem|broken|fails?|wrong|struggle|frustrating|stop\s+doing|never\s+do|"
            r"worst|why\s+.+\s+fails?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "educational_promise",
        re.compile(
            r"\b(here\s+is\s+how|here's\s+how|let\s+me\s+(?:show|explain)|"
            r"simple\s+way|step[- ]by[- ]step|\d+\s+(?:ways|things|steps|tips|rules|reasons)|"
            r"rule\s+of\s+thumb|framework)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "opinion",
        re.compile(
            r"\b(unpopular\s+opinion|i\s+believe|honestly|the\s+best\s+way|always\s+use|"
            r"overrated|underrated|matter\s+more\s+than)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "story_opening",
        re.compile(
            r"\b(imagine|years?\s+ago|one\s+day|when\s+i\s+(?:first|was|started)|"
            r"yesterday|last\s+(?:week|month|year)|there\s+was\s+a)\b",
            re.IGNORECASE,
        ),
    ),
)

_EXPLANATION_RE = re.compile(
    r"\b(because|since|the\s+reason|which\s+means|so\s+that|works\s+by|for\s+example|that's\s+how)\b",
    re.IGNORECASE,
)
_SOLUTION_RE = re.compile(
    r"\b(instead|fix|solution|solve|place\s+the|use\s+|switch\s+to|try\s+|keep\s+the|always\s+)\b",
    re.IGNORECASE,
)
_CONCLUSION_RE = re.compile(
    r"\b(therefore|finally|in\s+short|that's\s+why|thats\s+why|the\s+key|remember|"
    r"result|lesson|ultimately|in\s+conclusion|preserves|makes\s+the)\b",
    re.IGNORECASE,
)
_CONTRAST_RE = re.compile(
    r"\b(whereas|on\s+the\s+other\s+hand|however|unlike|instead\s+of|versus|vs\.?|myth|compared\s+to)\b",
    re.IGNORECASE,
)
_CONTEXT_OPEN_RE = re.compile(
    r"^(and|but|so|also|or|yet|however|then|which|plus|it|they|this|that|these|those|he|she)\b",
    re.IGNORECASE,
)
_WEAK_ENDING_RE = re.compile(
    r"\b(and|but|or|so|because|if|when|while|the|a|an|to|of|with|that|which|um|uh)[.!?]?$",
    re.IGNORECASE,
)
_TERMINAL_RE = re.compile(r'[.!?]["\u201d\u2019]?$')


@dataclass(frozen=True)
class EditorialWeights:
    """Configurable weights for editorial indicator scoring (NOT virality probabilities)."""

    hook_strength: float = 1.1
    narrative_completeness: float = 0.8
    payoff_quality: float = 0.7
    context_independence: float = 1.0
    topic_coherence: float = 1.0
    info_density: float = 0.9
    acoustic_energy: float = 0.35
    visual_suitability: float = 0.35
    topic_relevance: float = 1.8


@dataclass(frozen=True)
class NarrativeAnalysis:
    hook_type: str
    hook_score: float
    narrative_patterns: list[str]
    payoff_score: float
    completeness_score: float
    context_penalty: float
    penalties: list[str]
    unresolved_question: bool
    weak_ending: bool
    excessive_silence: bool


def classify_hook(opening_sentence: str) -> tuple[str, float]:
    """Classify the opening hook type and compute an explainable heuristic strength in [0, 1]."""
    text = opening_sentence.strip()
    if not text:
        return "none", 0.0
    matched: list[str] = []
    for hook_type, pattern in _HOOK_PATTERNS:
        if pattern.search(text):
            matched.append(hook_type)
    if not matched:
        return "none", 0.0
    primary = matched[0]
    score = 0.65 + 0.15 * (len(matched) - 1)
    if "?" in text:
        score += 0.2
    return primary, round(min(1.0, score), 3)


def analyze_narrative(
    sentences: list[str],
    *,
    silence_ratio: float = 0.0,
    pause_before_us: int = 0,
    is_first_unit: bool = False,
) -> NarrativeAnalysis:
    """Analyze discourse/narrative structure, setup-payoff completeness, and penalties."""
    if not sentences:
        return NarrativeAnalysis("none", 0.0, [], 0.0, 0.0, 1.0, ["empty_text"], False, True, False)

    opening = sentences[0].strip()
    closing = sentences[-1].strip()
    combined = " ".join(s.strip() for s in sentences)
    hook_type, hook_score = classify_hook(opening)

    patterns: list[str] = []
    if hook_type == "question" and len(sentences) >= 2 and not closing.endswith("?"):
        patterns.append("question_answer")
    if _EXPLANATION_RE.search(combined):
        patterns.append("claim_explanation")
    if any(p.search(opening) for t, p in _HOOK_PATTERNS if t == "problem") and _SOLUTION_RE.search(
        " ".join(sentences[1:]) or combined
    ):
        patterns.append("problem_solution")
    if hook_type == "story_opening" and _CONCLUSION_RE.search(closing):
        patterns.append("story_conclusion")
    if hook_type == "surprising_fact":
        patterns.append("surprising_revelation")
    if hook_type == "educational_promise":
        patterns.append("educational_insight")
    if _CONTRAST_RE.search(combined):
        patterns.append("contrasting_viewpoint")

    # Setup & payoff evaluation
    terminal = bool(_TERMINAL_RE.search(closing))
    unresolved_question = closing.endswith("?") and (len(sentences) == 1 or "?" in closing[-3:])
    weak_ending = (not terminal) or bool(_WEAK_ENDING_RE.search(closing))

    payoff = 0.35 if terminal else 0.0
    if _CONCLUSION_RE.search(closing):
        payoff += 0.45
    if "question_answer" in patterns or "problem_solution" in patterns:
        payoff += 0.25
    if unresolved_question:
        payoff = max(0.0, payoff - 0.5)
    if weak_ending:
        payoff = max(0.0, payoff - 0.35)
    payoff = round(min(1.0, payoff), 3)

    # Completeness
    completeness = 0.0
    if terminal and not weak_ending:
        completeness += 0.55
    if patterns:
        completeness += 0.25
    if len(sentences) >= 2 and not unresolved_question:
        completeness += 0.20
    completeness = round(min(1.0, completeness), 3)

    # Penalties for misleading / incomplete / context-dependent edits
    penalties: list[str] = []
    context_penalty = 0.0
    if _CONTEXT_OPEN_RE.match(opening):
        context_penalty += 0.85
        penalties.append("context_dependent_opening")
    elif not is_first_unit and pause_before_us < 120_000 and hook_score == 0.0:
        context_penalty += 0.25
        penalties.append("abrupt_mid_flow_start")

    if opening and opening[0].islower():
        context_penalty += 0.45
        penalties.append("mid_sentence_start")

    if unresolved_question:
        context_penalty += 0.5
        penalties.append("unresolved_question")

    if weak_ending:
        context_penalty += 0.4
        penalties.append("weak_or_incomplete_ending")

    excessive_silence = silence_ratio > 0.35
    if excessive_silence:
        context_penalty += 0.35
        penalties.append("excessive_silence")

    return NarrativeAnalysis(
        hook_type=hook_type,
        hook_score=hook_score,
        narrative_patterns=patterns,
        payoff_score=payoff,
        completeness_score=completeness,
        context_penalty=round(min(1.8, context_penalty), 3),
        penalties=penalties,
        unresolved_question=unresolved_question,
        weak_ending=weak_ending,
        excessive_silence=excessive_silence,
    )
