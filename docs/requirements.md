# Requirements and acceptance mapping

| Requirement | Implementation / evidence |
|---|---|
| Local ingestion, metadata, resource bounds | media.py, process.py; corrupt input and limit tests |
| YouTube when permitted | Not enabled: ADR-004, fail-closed URL tests; unmet full-scope requirement |
| Local ASR/VAD/word timestamps/cache | asr.py + pipeline.py; actual synthetic speech benchmark; invalid timestamps tests |
| Complete candidates, hook ranking/dedup | discovery.py; deterministic sentence windows, gap cutoff and lexical topic relevance |
| Semantic relevance | Basic lexical topic overlap only; embeddings/context reasoning deferred |
| Provider abstraction | providers.py typed request/response/protocol, capabilities, errors, asyncio cancellation; HTTP fixture tests |
| Vertical framing | Fit/blur and center, 1080×1920; stable static view; face awareness deferred |
| Captions | Pixel bounds, glyph checks, safe zones, word karaoke, SRT/ASS; actual frame review |
| Rendering | NVENC/libx264, AAC, CFR30, atomic final artifact and FFprobe validation |
| Job persistence and recovery | SQLite/WAL, process locks, cancellation bit, explicit new-job restart |
| Privacy | No implicit model download, cloud inference or credential loading; private CLI umask |
| Tests | Offline tests plus actual model-backed synthetic E2E; see benchmarks |

Acceptance tolerances: exact 1080×1920, H.264/AAC, yuv420p; requested duration within 120ms, stream start mismatch <=80ms, stream duration mismatch <=120ms; no caption overflow in reviewed fixture; corrupt media rejected; invalid provider output cannot alter times or execute tools; CPU encoding succeeds after forced encoder failure; no word timing invented. These are engineering gates, not validated perceptual lip-sync or editorial quality metrics.

Phase 2 corpus gate: at least 20 authorized videos spanning monologue, two-person interview, lecture/slides, accents, silence/music and fast movement. Human review must label context preservation, complete thoughts, crop damage, caption accuracy/readability. Establish WER/alignment error, boundary quality and framing metrics before optimizing. No quality threshold or virality performance is invented without this corpus.
