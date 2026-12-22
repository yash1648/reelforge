"""Neural/LSA semantic embeddings, caching, topic segmentation, and hierarchical clip selection."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .core import US, Clip, ForgeError, Transcript, Word, frame_time
from .multimodal import AudioFeatures
from .narrative import EditorialWeights, analyze_narrative

EMBED_MODEL_REGISTRY: dict[str, dict[str, Any]] = {
    "bge-small-en-v1.5": {
        "repo": "BAAI/bge-small-en-v1.5",
        "license": "MIT",
        "dim": 384,
        "approx_int8_mb": 33,
        "query_prefix": "Represent this sentence for searching relevant passages: ",
        "passage_prefix": "",
        "required_files": ["model.onnx", "tokenizer.json"],
    },
    "e5-small-v2": {
        "repo": "intfloat/e5-small-v2",
        "license": "MIT",
        "dim": 384,
        "approx_int8_mb": 33,
        "query_prefix": "query: ",
        "passage_prefix": "passage: ",
        "required_files": ["model.onnx", "tokenizer.json"],
    },
    "all-MiniLM-L6-v2": {
        "repo": "sentence-transformers/all-MiniLM-L6-v2",
        "license": "Apache-2.0",
        "dim": 384,
        "approx_int8_mb": 23,
        "query_prefix": "",
        "passage_prefix": "",
        "required_files": ["model.onnx", "tokenizer.json"],
    },
}

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "in",
        "on",
        "at",
        "to",
        "for",
        "of",
        "with",
        "by",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "will",
        "would",
        "could",
        "should",
        "can",
        "may",
        "might",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "they",
        "them",
        "their",
        "we",
        "you",
        "your",
        "i",
        "me",
        "my",
        "he",
        "she",
        "his",
        "her",
        "as",
        "from",
        "so",
        "just",
        "very",
        "really",
        "about",
        "into",
        "than",
        "then",
    }
)

_TERMINAL_RE = re.compile(r'[.!?]["\u201d\u2019]?$')


@dataclass(frozen=True)
class SentenceUnit:
    start: int
    end: int
    text: str
    word_count: int
    speech_us: int
    pause_before_us: int


class EmbeddingCache:
    """Content-addressed numpy vector cache with 0o600 permissions and safe invalidation."""

    def __init__(self, root: Path) -> None:
        self.dir = root / "embed_cache"
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.dir, 0o700)
        except OSError:
            pass
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(model_id: str, model_digest: str, text: str) -> str:
        raw = json.dumps(
            {"model_id": model_id, "model_digest": model_digest, "text": text},
            sort_keys=True,
            ensure_ascii=False,
        ).encode()
        return hashlib.sha256(raw).hexdigest()

    def _safe_path(self, cache_key: str) -> Path | None:
        if len(cache_key) != 64 or not all(c in "0123456789abcdef" for c in cache_key):
            return None
        path = self.dir / f"{cache_key}.npy"
        if path.is_symlink():
            return None
        return path

    def get(self, cache_key: str) -> np.ndarray | None:
        path = self._safe_path(cache_key)
        if path is None or not path.is_file():
            self.misses += 1
            return None
        try:
            arr = np.load(path, allow_pickle=False)
            self.hits += 1
            return arr.astype(np.float32)
        except (OSError, ValueError):
            self.misses += 1
            return None

    def put(self, cache_key: str, vec: np.ndarray) -> None:
        path = self._safe_path(cache_key)
        if path is None:
            return
        tmp = self.dir / f"{cache_key}.{uuid.uuid4().hex[:10]}.tmp.npy"
        np.save(tmp, vec.astype(np.float32), allow_pickle=False)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)

    def clear(self) -> int:
        count = 0
        for item in self.dir.glob("*.npy"):
            if not item.is_symlink():
                item.unlink(missing_ok=True)
                count += 1
        return count


def segment_sentences(transcript: Transcript) -> list[SentenceUnit]:
    """Split transcript into sentence/discourse units using punctuation and prosodic pauses."""
    units: list[SentenceUnit] = []
    prev_end = 0
    for seg in transcript.segments:
        if seg.words:
            group: list[Word] = []
            for idx, w in enumerate(seg.words):
                if group and idx > 0:
                    gap = w.start - seg.words[idx - 1].end
                    if gap >= 900_000 and len(group) >= 5:
                        text = " ".join(x.text for x in group)
                        speech = sum(x.end - x.start for x in group)
                        units.append(
                            SentenceUnit(
                                group[0].start,
                                group[-1].end,
                                text,
                                len(group),
                                speech,
                                max(0, group[0].start - prev_end),
                            )
                        )
                        prev_end = group[-1].end
                        group = []
                group.append(w)
                if _TERMINAL_RE.search(w.text):
                    text = " ".join(x.text for x in group)
                    speech = sum(x.end - x.start for x in group)
                    units.append(
                        SentenceUnit(
                            group[0].start,
                            w.end,
                            text,
                            len(group),
                            speech,
                            max(0, group[0].start - prev_end),
                        )
                    )
                    prev_end = w.end
                    group = []
            if group:
                text = " ".join(x.text for x in group)
                speech = sum(x.end - x.start for x in group)
                units.append(
                    SentenceUnit(
                        group[0].start,
                        group[-1].end,
                        text,
                        len(group),
                        speech,
                        max(0, group[0].start - prev_end),
                    )
                )
                prev_end = group[-1].end
        else:
            words = seg.text.split()
            units.append(
                SentenceUnit(
                    seg.start,
                    seg.end,
                    seg.text,
                    len(words),
                    seg.end - seg.start,
                    max(0, seg.start - prev_end),
                )
            )
            prev_end = seg.end
    return units


def _tokenize_features(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 1]
    content = [w for w in words if w not in _STOPWORDS]
    feats = list(content)
    for i in range(len(content) - 1):
        feats.append(f"{content[i]}_{content[i + 1]}")
    for w in content:
        if len(w) >= 4:
            for k in range(len(w) - 3):
                feats.append(f"#{w[k : k + 4]}")
    return feats or words


class LocalEmbedder:
    """Deterministic local embedder: batched ONNX transformer with cache or TF-IDF+LSA."""

    def __init__(
        self,
        texts: list[str],
        embed_model: Path | None = None,
        *,
        cache: EmbeddingCache | None = None,
        batch_size: int = 16,
    ) -> None:
        self._onnx_session: Any = None
        self._tokenizer: Any = None
        self._vocab: dict[str, int] = {}
        self._idf: np.ndarray | None = None
        self._proj: np.ndarray | None = None
        self.cache = cache
        self.batch_size = max(1, batch_size)
        self.model_id = "tfidf-lsa-v1"
        self.model_digest = "builtin"
        self.query_prefix = ""
        self.passage_prefix = ""

        if embed_model is not None:
            model_dir = embed_model.expanduser().resolve()
            onnx_file = model_dir / "model.onnx"
            tok_file = model_dir / "tokenizer.json"
            if not onnx_file.is_file() or not tok_file.is_file():
                raise ForgeError(
                    "Embedding model directory must contain model.onnx and tokenizer.json"
                )
            import onnxruntime as ort
            from tokenizers import Tokenizer

            self._onnx_session = ort.InferenceSession(
                str(onnx_file), providers=["CPUExecutionProvider"]
            )
            self._tokenizer = Tokenizer.from_file(str(tok_file))
            self.model_id = model_dir.name
            for name, spec in EMBED_MODEL_REGISTRY.items():
                if name.lower() in model_dir.name.lower():
                    self.query_prefix = str(spec["query_prefix"])
                    self.passage_prefix = str(spec["passage_prefix"])
                    break
            h = hashlib.sha256()
            for f in (onnx_file, tok_file):
                h.update(f.name.encode())
                h.update(str(f.stat().st_size).encode())
            self.model_digest = h.hexdigest()[:16]
        else:
            self._fit_lsa(texts)

    def _fit_lsa(self, texts: list[str]) -> None:
        docs = [_tokenize_features(t) for t in texts]
        df: dict[str, int] = {}
        for doc in docs:
            for term in set(doc):
                df[term] = df.get(term, 0) + 1
        vocab = {term: idx for idx, term in enumerate(sorted(df))}
        self._vocab = vocab
        n_docs = max(1, len(docs))
        n_terms = len(vocab)
        if n_terms == 0:
            self._idf = np.zeros(0, dtype=np.float32)
            self._proj = np.zeros((0, 1), dtype=np.float32)
            return
        idf = np.array(
            [math.log((1 + n_docs) / (1 + df[t])) + 1.0 for t in sorted(df)],
            dtype=np.float32,
        )
        self._idf = idf
        mat = np.zeros((n_docs, n_terms), dtype=np.float32)
        for i, doc in enumerate(docs):
            for term in doc:
                mat[i, vocab[term]] += 1.0
        mat = np.log1p(mat) * idf
        k = min(64, n_docs, n_terms)
        if k >= 1 and n_docs >= 2:
            _u, _s, vt = np.linalg.svd(mat, full_matrices=False)
            self._proj = vt[:k].T.astype(np.float32)
        else:
            self._proj = np.eye(n_terms, k=min(64, n_terms), dtype=np.float32)

    def _encode_onnx_batch(self, batch: list[str]) -> np.ndarray:
        encodings = [self._tokenizer.encode(t) for t in batch]
        max_len = max(1, min(256, max(len(e.ids) for e in encodings)))
        input_ids = np.zeros((len(batch), max_len), dtype=np.int64)
        attention_mask = np.zeros((len(batch), max_len), dtype=np.int64)
        for i, enc in enumerate(encodings):
            ids = enc.ids[:max_len]
            input_ids[i, : len(ids)] = ids
            attention_mask[i, : len(ids)] = 1
        feeds: dict[str, np.ndarray] = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
        }
        input_names = {inp.name for inp in self._onnx_session.get_inputs()}
        if "token_type_ids" in input_names:
            feeds["token_type_ids"] = np.zeros_like(input_ids)
        outputs = self._onnx_session.run(None, feeds)[0]
        mask = attention_mask[:, :, None].astype(np.float32)
        pooled = (outputs * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1e-6)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        return (pooled / np.maximum(norms, 1e-8)).astype(np.float32)

    def encode(self, texts: list[str], *, is_query: bool = False) -> np.ndarray:
        if not texts:
            return np.zeros((0, 1), dtype=np.float32)
        if self._onnx_session is not None and self._tokenizer is not None:
            prefix = self.query_prefix if is_query else self.passage_prefix
            prefixed = [prefix + t for t in texts]
            results: list[np.ndarray | None] = [None] * len(prefixed)
            missing_idx: list[int] = []
            for idx, txt in enumerate(prefixed):
                if self.cache is not None:
                    ck = self.cache.key(self.model_id, self.model_digest, txt)
                    hit = self.cache.get(ck)
                    if hit is not None:
                        results[idx] = hit
                        continue
                missing_idx.append(idx)
            for start in range(0, len(missing_idx), self.batch_size):
                chunk_idx = missing_idx[start : start + self.batch_size]
                chunk_texts = [prefixed[i] for i in chunk_idx]
                vecs = self._encode_onnx_batch(chunk_texts)
                for row, orig_idx in enumerate(chunk_idx):
                    results[orig_idx] = vecs[row]
                    if self.cache is not None:
                        ck = self.cache.key(self.model_id, self.model_digest, prefixed[orig_idx])
                        self.cache.put(ck, vecs[row])
            return np.vstack([r for r in results if r is not None]).astype(np.float32)

        assert self._idf is not None and self._proj is not None
        if not self._vocab:
            return np.zeros((len(texts), 1), dtype=np.float32)
        mat = np.zeros((len(texts), len(self._vocab)), dtype=np.float32)
        for i, t in enumerate(texts):
            for term in _tokenize_features(t):
                col = self._vocab.get(term)
                if col is not None:
                    mat[i, col] += 1.0
        dense = (np.log1p(mat) * self._idf) @ self._proj
        norms = np.linalg.norm(dense, axis=1, keepdims=True)
        return (dense / np.maximum(norms, 1e-8)).astype(np.float32)


def segment_topics(embeddings: np.ndarray, window: int = 2) -> list[int]:
    """TextTiling-inspired topic boundary detection using adjacent block cosine similarity."""
    n = len(embeddings)
    if n == 0:
        return []
    if n <= 2:
        return [0] * n
    sims: list[float] = []
    for i in range(1, n):
        left = embeddings[max(0, i - window) : i].mean(axis=0)
        right = embeddings[i : min(n, i + window)].mean(axis=0)
        denom = float(np.linalg.norm(left) * np.linalg.norm(right))
        sim = float(np.dot(left, right) / denom) if denom > 1e-8 else 0.0
        sims.append(sim)
    arr = np.array(sims, dtype=np.float32)
    threshold = float(arr.mean() - 0.5 * arr.std())
    topic_ids = [0]
    current = 0
    for idx, sim in enumerate(sims):
        is_min = (idx == 0 or sim <= sims[idx - 1]) and (
            idx == len(sims) - 1 or sim <= sims[idx + 1]
        )
        if is_min and sim < threshold:
            current += 1
        topic_ids.append(current)
    return topic_ids


def build_paragraph_embeddings(
    embeddings: np.ndarray, topic_ids: list[int]
) -> dict[int, np.ndarray]:
    """Aggregate sentence embeddings into L2-normalized topic/paragraph embeddings."""
    groups: dict[int, list[np.ndarray]] = {}
    for vec, tid in zip(embeddings, topic_ids, strict=False):
        groups.setdefault(tid, []).append(vec)
    out: dict[int, np.ndarray] = {}
    for tid, vecs in groups.items():
        mean = np.mean(np.vstack(vecs), axis=0)
        norm = float(np.linalg.norm(mean))
        out[tid] = (mean / norm).astype(np.float32) if norm > 1e-8 else mean.astype(np.float32)
    return out


def search_segments(
    query: str,
    transcript: Transcript,
    *,
    top_k: int = 5,
    embed_model: Path | None = None,
    cache: EmbeddingCache | None = None,
) -> list[dict[str, Any]]:
    """Semantic similarity search over transcript sentence units."""
    units = segment_sentences(transcript)
    if not units or not query.strip():
        return []
    texts = [u.text for u in units]
    embedder = LocalEmbedder(texts, embed_model=embed_model, cache=cache)
    embs = embedder.encode(texts, is_query=False)
    q_vec = embedder.encode([query], is_query=True)[0]
    scores = embs @ q_vec
    ranked_idx = np.argsort(-scores)[: max(1, top_k)]
    return [
        {
            "start_s": round(units[int(i)].start / US, 3),
            "end_s": round(units[int(i)].end / US, 3),
            "score": round(float(scores[int(i)]), 4),
            "text": units[int(i)].text,
        }
        for i in ranked_idx
    ]


def semantic_candidates(
    transcript: Transcript,
    duration: int,
    minimum: float = 15,
    maximum: float = 60,
    count: int = 3,
    topic: str = "",
    embed_model: Path | None = None,
    *,
    weights: EditorialWeights | None = None,
    audio_features_fn: Any = None,
    embed_cache: EmbeddingCache | None = None,
    shortlist_cap: int | None = None,
) -> list[Clip]:
    """Hierarchical long-video highlight selection with narrative, multimodal, and semantic scoring."""
    if not 1 <= minimum <= maximum <= 180 or not 1 <= count <= 20:
        raise ValueError("Require 1 <= min <= max <= 180 and 1 <= count <= 20")
    units = segment_sentences(transcript)
    if not units:
        return []

    w = weights or EditorialWeights()
    max_window_units = 14

    # Stage 1–3: Generate bounded discourse-aligned windows & inexpensive narrative pre-score
    raw_windows: list[tuple[int, int, int, int, int, int, list[str], float, Any]] = []
    for i, u_start in enumerate(units):
        texts: list[str] = []
        speech = 0
        words_total = 0
        for j in range(i, min(len(units), i + max_window_units)):
            u = units[j]
            if j > i and u.start - units[j - 1].end > 2 * US:
                break
            texts.append(u.text)
            speech += u.speech_us
            words_total += u.word_count
            left = frame_time(max(0, u_start.start - 120_000))
            right = min(frame_time(duration), frame_time(u.end + 180_000, up=True))
            length_s = (right - left) / US
            if length_s > maximum:
                break
            if length_s < minimum:
                continue
            combined = " ".join(texts)
            if not _TERMINAL_RE.search(combined):
                continue

            audio_feat: AudioFeatures | None = (
                audio_features_fn(left, right) if audio_features_fn is not None else None
            )
            silence_ratio = (
                audio_feat.silence_ratio
                if audio_feat is not None
                else max(0.0, 1.0 - speech / max(1, right - left))
            )
            nar = analyze_narrative(
                texts,
                silence_ratio=silence_ratio,
                pause_before_us=u_start.pause_before_us,
                is_first_unit=(i == 0),
            )
            pre_score = (
                w.hook_strength * nar.hook_score
                + w.narrative_completeness * nar.completeness_score
                + w.payoff_quality * nar.payoff_score
                - w.context_independence * nar.context_penalty
            )
            raw_windows.append(
                (i, j, left, right, speech, words_total, list(texts), pre_score, nar)
            )

    if not raw_windows:
        return []

    # Stage 4: Hierarchical shortlist cap to keep long 60+ min videos fast
    cap = shortlist_cap if shortlist_cap is not None else max(32, count * 12)
    raw_windows.sort(key=lambda item: (-item[7], item[2], item[3]))
    shortlist = raw_windows[:cap]

    # Stage 5: Embeddings & topic segmentation over active discourse units
    unit_texts = [u.text for u in units]
    embedder = LocalEmbedder(unit_texts, embed_model=embed_model, cache=embed_cache)
    unit_embs = embedder.encode(unit_texts, is_query=False)
    topic_ids = segment_topics(unit_embs)
    query_emb = embedder.encode([topic], is_query=True)[0] if topic.strip() else None
    keywords = {tok for tok in re.findall(r"\w+", topic.lower()) if tok not in _STOPWORDS}

    ranked: list[tuple[Clip, np.ndarray, int]] = []
    for i, j, left, right, speech, words_total, texts, _pre, nar in shortlist:
        combined = " ".join(texts)
        topics_seen = set(topic_ids[i : j + 1])
        primary_topic = topic_ids[i]

        win_embs = unit_embs[i : j + 1]
        centroid = win_embs.mean(axis=0)
        c_norm = float(np.linalg.norm(centroid))
        if c_norm > 1e-8:
            centroid = centroid / c_norm
        coherence = float(np.mean(win_embs @ centroid)) if len(win_embs) > 1 else 0.85
        if len(topics_seen) > 1:
            coherence *= max(0.4, 1.0 - 0.25 * (len(topics_seen) - 1))

        speech_density = min(1.0, speech / max(1, right - left))
        tokens = [
            tok for tok in re.findall(r"[a-z0-9']+", combined.lower()) if tok not in _STOPWORDS
        ]
        lexical_div = len(set(tokens)) / max(1, len(tokens))
        wps = words_total / max(0.5, speech / US)
        cadence = 1.0 if 1.8 <= wps <= 4.0 else max(0.3, 1.0 - abs(wps - 2.9) * 0.25)
        info_density = 0.45 * speech_density + 0.35 * lexical_div + 0.20 * cadence

        audio_bonus = 0.0
        if audio_features_fn is not None:
            af: AudioFeatures = audio_features_fn(left, right)
            audio_bonus = (
                0.45 * af.rms_energy + 0.35 * af.energy_variation + 0.20 * af.pitch_variation_proxy
            )

        topic_rel = 0.0
        if query_emb is not None:
            sem_rel = max(0.0, float(np.dot(centroid, query_emb)))
            lex_rel = len(keywords & set(tokens)) / max(1, len(keywords)) if keywords else 0.0
            topic_rel = 0.6 * sem_rel + 0.4 * lex_rel

        score = round(
            1.5
            + w.hook_strength * nar.hook_score
            + w.narrative_completeness * nar.completeness_score
            + w.payoff_quality * nar.payoff_score
            + w.topic_coherence * coherence
            + w.info_density * info_density
            + w.acoustic_energy * audio_bonus
            + w.topic_relevance * topic_rel
            - w.context_independence * nar.context_penalty,
            4,
        )
        reasons = [
            f"embedder:{embedder.model_id}",
            f"hook:{nar.hook_type} {nar.hook_score:.2f}",
            f"completeness {nar.completeness_score:.2f}",
            f"payoff {nar.payoff_score:.2f}",
            f"topic coherence {coherence:.2f}",
            f"info density {info_density:.2f}",
        ]
        if nar.narrative_patterns:
            reasons.append("narrative:" + ",".join(nar.narrative_patterns))
        if topic.strip():
            reasons.append(f"topic relevance {topic_rel:.2f}")
        if audio_features_fn is not None:
            reasons.append(f"acoustic {audio_bonus:.2f}")
        for pen in nar.penalties:
            reasons.append(f"penalty:{pen}")

        ranked.append((Clip(left, right, score, reasons, combined), centroid, primary_topic))

    # Stage 6: Cross-topic diversity & two-pass semantic + temporal deduplication
    selected: list[Clip] = []
    selected_embs: list[np.ndarray] = []
    used_topics: set[int] = set()
    pool = sorted(ranked, key=lambda item: (-item[0].score, item[0].start, item[0].end))
    for sim_threshold in (0.78, 1.01):
        while pool and len(selected) < count:
            best_idx = -1
            best_mmr = -1e9
            for idx, (clip, emb, tid) in enumerate(pool):
                if any(
                    max(0, min(clip.end, s.end) - max(clip.start, s.start))
                    / min(clip.end - clip.start, s.end - s.start)
                    >= 0.5
                    for s in selected
                ):
                    continue
                max_sim = max((float(np.dot(emb, se)) for se in selected_embs), default=0.0)
                if max_sim >= sim_threshold:
                    continue
                topic_bonus = 0.2 if (tid not in used_topics and used_topics) else 0.0
                mmr = clip.score + topic_bonus - 0.35 * max_sim
                if mmr > best_mmr:
                    best_mmr = mmr
                    best_idx = idx
            if best_idx < 0:
                break
            chosen_clip, chosen_emb, chosen_tid = pool.pop(best_idx)
            selected.append(chosen_clip)
            selected_embs.append(chosen_emb)
            used_topics.add(chosen_tid)
    return selected
