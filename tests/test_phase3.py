import math

import numpy as np
import pytest

from reelforge.context_pack import InferenceCache
from reelforge.core import US, Clip, ForgeError, Segment, Transcript, Word
from reelforge.director import validate_director_response
from reelforge.discovery import candidates
from reelforge.feedback import FeedbackStore
from reelforge.multimodal import extract_audio_features
from reelforge.narrative import analyze_narrative, classify_hook
from reelforge.providers import CompatibleAPI, ProviderError
from reelforge.scheduler import GpuSnapshot, choose_asr_device
from reelforge.semantic import EmbeddingCache, build_paragraph_embeddings, search_segments


def test_narrative_and_hook_intelligence():
    h_type, h_score = classify_hook("Why do captions matter so much?")
    assert h_type == "question" and h_score >= 0.8

    h_prob, _ = classify_hook("Stop doing this common editing mistake.")
    assert h_prob == "problem"

    # Complete Q&A with payoff
    good = analyze_narrative(
        [
            "Why do captions help viewers?",
            "Because many people watch on mute, so readable captions preserve your message.",
        ],
        silence_ratio=0.05,
        pause_before_us=500_000,
    )
    assert "question_answer" in good.narrative_patterns
    assert "claim_explanation" in good.narrative_patterns
    assert good.payoff_score > 0.5
    assert good.context_penalty == 0.0

    # Context-dependent + unresolved question + weak ending + silence
    bad = analyze_narrative(
        ["and then it also asks why?"],
        silence_ratio=0.5,
        pause_before_us=50_000,
    )
    assert bad.unresolved_question is True
    assert bad.excessive_silence is True
    assert bad.context_penalty >= 1.0
    assert "context_dependent_opening" in bad.penalties


def test_embedding_cache_and_semantic_search(tmp_path):
    cache = EmbeddingCache(tmp_path)
    k = cache.key("bge-small-en-v1.5", "abc123", "hello world")
    assert cache.get(k) is None
    vec = np.array([0.6, 0.8], dtype=np.float32)
    cache.put(k, vec)
    loaded = cache.get(k)
    assert loaded is not None and np.allclose(loaded, vec)
    assert cache.hits == 1 and cache.misses == 1
    assert cache.clear() == 1
    assert cache.get(k) is None

    tr = Transcript(
        [
            Segment(0, 5 * US, "Microphone placement eliminates echo and improves vocal clarity."),
            Segment(
                5 * US, 10 * US, "Integer microseconds prevent audio drift across 30fps edits."
            ),
        ]
    )
    hits = search_segments("audio drift microseconds", tr, top_k=1)
    assert len(hits) == 1
    assert "microseconds" in hits[0]["text"].lower()

    para = build_paragraph_embeddings(np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32), [0, 1])
    assert len(para) == 2


def test_long_transcript_hierarchical_selection():
    segs = [
        Segment(
            i * 10 * US,
            i * 10 * US + 9 * US,
            (
                "Why do integer timestamps prevent drift? Because rounding errors accumulate over time."
                if i % 5 == 0
                else f"And filler sentence number {i} continues the previous point."
            ),
        )
        for i in range(120)  # 20 minutes
    ]
    tr = Transcript(segs)
    selected = candidates(tr, 1200 * US, minimum=8, maximum=22, count=3, shortlist_cap=20)
    assert len(selected) == 3
    assert "Why do integer timestamps" in selected[0].text


def test_multimodal_audio_features():
    sr = 16000
    t = np.linspace(0, 2.0, sr * 2, endpoint=False)
    # 1s sine tone (speech-like energy) + 1s silence
    samples = np.concatenate([0.15 * np.sin(2 * math.pi * 220 * t[:sr]), np.zeros(sr)]).astype(
        np.float32
    )
    af = extract_audio_features(samples, sr, 0, 2 * US)
    assert 0.35 <= af.silence_ratio <= 0.65
    assert af.rms_energy > 0.2
    assert af.longest_pause_s >= 0.8


def test_feedback_store_persistence_and_export(tmp_path):
    fb = FeedbackStore(tmp_path)
    fid = fb.add(
        job_id="a" * 32,
        candidate_idx=0,
        decision="accept",
        hook_rating=5,
        completeness_rating=4,
        notes="Clear Q&A hook",
    )
    assert fid
    items = fb.list_all()
    assert len(items) == 1
    assert items[0]["schema_version"] == 1
    assert '"accept"' in fb.export("jsonl")
    assert '"decision": "accept"' in fb.export("json")

    with pytest.raises(ForgeError, match="decision"):
        fb.add(job_id="a" * 32, candidate_idx=0, decision="maybe")
    with pytest.raises(ForgeError, match="between 1 and 5"):
        fb.add(job_id="a" * 32, candidate_idx=0, decision="reject", hook_rating=9)


def test_phase3_security_hardening(tmp_path):
    # InferenceCache endpoint scoping + invalidate + permissions
    ic = InferenceCache(tmp_path)
    k1 = ic.key(provider="compatible", endpoint="ep1", model="m", quality="balanced", payload={})
    k2 = ic.key(provider="compatible", endpoint="ep2", model="m", quality="balanced", payload={})
    assert k1 != k2
    ic.put(k1, {"v": 1})
    assert (ic.dir / f"{k1}.json").stat().st_mode & 0o777 == 0o600
    assert ic.invalidate(k1) is True
    assert ic.get(k1) is None

    # Director prevents trim_leading_silence from cutting into spoken words
    tr = Transcript(
        [
            Segment(
                0,
                5 * US,
                "Hello world.",
                [Word(100_000, 600_000, "Hello"), Word(700_000, 1_500_000, "world.")],
            )
        ]
    )
    cands = [Clip(0, 5 * US, 3.0, [], "Hello world.")]
    plan = validate_director_response(
        {
            "selected_clips": [
                {
                    "candidate_id": 0,
                    "evidence_segment_indices": [0],
                    "trim_leading_silence_s": 0.5,
                    "rationale": "Trim lead",
                }
            ]
        },
        candidates=cands,
        transcript=tr,
        duration_us=5 * US,
        default_framing="fit",
        default_preset="clean_minimal",
        provider_name="mock",
        model_name="m",
    )
    assert plan.clips[0].trim_leading_silence_us <= 60_000

    # Director rejects NaN / Inf and bool timestamps
    with pytest.raises(ForgeError, match="finite numbers"):
        validate_director_response(
            {
                "selected_clips": [
                    {
                        "candidate_id": 0,
                        "start_s": float("nan"),
                        "evidence_segment_indices": [0],
                        "rationale": "x",
                    }
                ]
            },
            candidates=cands,
            transcript=tr,
            duration_us=5 * US,
            default_framing="fit",
            default_preset="clean_minimal",
            provider_name="mock",
            model_name="m",
        )

    # CompatibleAPI rejects remote HTTPS without allow_remote_api
    with pytest.raises(ProviderError, match="unsafe_endpoint"):
        CompatibleAPI("https://api.openai.com/v1", "gpt-4o-mini", allow_remote_api=False)


def test_hardware_scheduler_vram_guard(monkeypatch):
    monkeypatch.setattr(
        "reelforge.scheduler.probe_gpu",
        lambda: GpuSnapshot(True, "GTX 1650 Ti", 4096, 3200, 896, 50),
    )
    dev, warn = choose_asr_device("cuda", min_cuda_free_mib=1600)
    assert dev == "cpu"
    assert warn is not None and "VRAM" in warn

    monkeypatch.setattr(
        "reelforge.scheduler.probe_gpu",
        lambda: GpuSnapshot(True, "GTX 1650 Ti", 4096, 200, 3896, 5),
    )
    dev2, warn2 = choose_asr_device("auto", min_cuda_free_mib=1600)
    assert dev2 == "cuda"
    assert warn2 is None
