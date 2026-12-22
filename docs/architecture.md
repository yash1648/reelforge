# Architecture and feasibility

## Decision
A Python orchestration layer around existing multimedia/inference engines is feasible on this machine. FFmpeg handles decoding, frame conversion, subtitles and encoding; Faster-Whisper supplies speech evidence. Explicit validated IR, persistent stage state and provenance distinguish the design from opaque command generation. No Rust is warranted before profiling.

Pipeline: validate/copy source → probe persistent bytes → normalize 16kHz PCM → local ASR/VAD → validate transcript → select complete sentence windows → optional provider reordering → validate IR → captions/framing → encode → probe output → atomically promote artifact. Sources remain immutable per job. Failures retain stage and safe error category.

## Hardware discovery (2026-12-22)
Python system 3.14.10, project 3.12.14; Rust 1.100.1; Node 24.24.0; FFmpeg n9.1, GPL/version3 build with libass/libx264/NVENC/VA-API; CUDA compiler 13.5; NVIDIA driver 620.85.02; GTX 1650 Ti 4096 MiB; AMD Renoir integrated graphics. Approximately 15 GiB physical RAM, 5.9–6.7 GiB initially available, 268 GiB filesystem free. These fluctuate. Sandbox initially hid GPUs; unrestricted runtime probes supersede the failed initial audit. `vainfo` is absent. See raw `evidence/doctor.json` and benchmarks for actual encode tests. Compiler presence alone establishes neither inference nor encoding support.

## Technology evaluation

| Concern | Choice / trade-off |
|---|---|
| Recognition | Faster-Whisper small.en baseline, local CTranslate2; larger/multilingual model explicit. Same model retained on CPU fallback. No accuracy benchmark claimed. |
| Word alignment | Whisper cross-attention word estimates. Invalid words discarded with warning. WhisperX forced alignment deferred: extra torch/model memory and language-specific weights/licenses. |
| Activity | Bundled Silero VAD via Faster-Whisper. Long silence splits candidate windows. |
| Scene detection | PySceneDetect candidate for Phase 2; BSD library, decoded-frame cost. No scene transitions fabricated in Phase 1. |
| Face tracking | OpenCV detector + tracker or MediaPipe plausible; library/model licensing and identity switches must be checked separately. Deferred until representative footage and track-quality tests. |
| Reframing | Default fit over blurred source background preserves full content. Static centered crop explicitly chosen. Static camera is stable with zero motion; it does not track subjects. |
| Captions | libass + DejaVu Sans, Pillow pixel-width layout and fontTools coverage validation. Unsupported glyphs fail before encoding. Word karaoke only with measured alignment. |
| Rendering | H.264/AAC/yuv420p, 1080×1920, CFR30. NVENC smoke-tested then full-render fallback to libx264 CRF18. VA-API evaluation separate; no automatic adoption without comparable quality evidence. |
| Runtime AI | No-LLM baseline; explicit loopback HTTP compatible API can only reorder valid clip IDs. No tools, commands or arbitrary editing filters. |

## IR v1
Source SHA-256, source duration in integer microseconds, output 1080×1920 at rational 30/1 fps, enum framing, ordered clips with half-open source `[start,end)` intervals, heuristic score/reasons/text. Floor/ceil to output-frame grid at boundaries; source ASR timestamps retain original precision. Padding is bounded by source duration. JSON schema document is illustrative; Python validation is authoritative. Render rejects unsupported framing; timeline validation precedes side effects. No arbitrary FFmpeg expressions, paths or commands from models.

Bitwise determinism is not claimed for inference or encoders. Persisted transcript + configuration produces deterministic candidate ordering and edit intervals. Version the algorithm/cache salt when changing preprocessing, inference settings or discovery. Cache keys include source bytes, model contents, device policy and ASR/CT2 package versions. Cache reads are revalidated. GPU/driver changes may change inference; persisted artifacts remain the reproducible record.

## Jobs and recovery
SQLite WAL stores job lifecycle/config; stage artifacts hold large data. Unique job directories, atomic JSON replacement, lock held throughout execution, cancellation bit polled during external processes and major stages. Process groups are killed on cancellation/timeout; Linux parent-death signal prevents workers surviving a killed CLI. Memory sampled every 50ms, logs bounded, file-size rlimit applied. A dead worker is explicitly recovered and restarted as a new job; partial resumes are intentionally absent. No automatic queue daemon, retention policy or distributed workers.

## Provider feasibility
Official docs were checked on 2026-12-22. Installed CLI versions: Codex 0.179.0, AGY 1.6.2, OpenCode 2.6.6; Ollama client 0.40.19 with no running localhost server. No credentials inspected or inference calls made through these agents.

- [Codex SDK](https://github.com/openai/codex/blob/main/sdk/python/README.md) supports programmatic agent threads. [Authentication docs](https://learn.chatgpt.com/docs/auth) distinguish Codex authentication and general Platform API access. This does not establish approval for arbitrary ReelForge inference. Disabled pending usage review and tool-isolation validation.
- [AGY official docs](https://antigravity.google/docs/overview/?tab=cli) expose CLI/SDK surfaces. Installed presence and documented SDK do not verify allowed subscription use or a safe pure-inference contract. Disabled.
- [OpenCode API](https://opencode.ai/docs/build/api) exposes programmatic agent functionality. Backend terms, model credentials and tool permissions are independent. Disabled.
- [Ollama compatibility](https://docs.ollama.com/api/openai-compatibility) offers local `/v1` inference. Adapter tested against a real loopback HTTP contract fixture, not a loaded Ollama model. Capabilities query `/models`; JSON responses must be a complete permutation of supplied clip IDs. Timeouts, cancellation and classified errors are implemented. Remote endpoints/authentication intentionally absent in this MVP.

## Feasibility boundary
A real local vertical slice is feasible. High-quality autonomous editorial decisions are unproven. No claim of face tracking, scene-aware cutting, general semantic comprehension, YouTube support or validated virality. Full Phase 1 acceptance and Phase 2 production-quality work remain gated by these recorded limitations and a diverse rights-cleared evaluation set.

## Phase 9/10 status update (2026-12-22)

The Phase 1 feasibility text above is retained as the original design record. Since
then the implementation grew into the modules listed in `src/reelforge/`:

- **Ingestion/media**: `media.py`, `ingest_remote.py` (opt-in, disabled by default).
- **Intelligence**: `asr.py`, `discovery.py`, `semantic.py`, `narrative.py`,
  `multimodal.py`, `director.py`, `feedback.py`.
- **Vision/creative**: `vision.py`, `asd.py`, `profiles.py`, `creative.py`,
  `captions.py`, `effects.py`, `audio_dsp.py`.
- **Render/quality**: `render.py`, `qa.py`, `qc.py`, `repair.py`, `bundles.py`.
- **Operations**: `scheduler.py`, `hardware.py`, `cache_mgr.py`, `store.py`,
  `process.py`, `assets.py`, `models_mgr.py`.
- **Studio**: `server/{app,projects,schemas,security}.py` + `studio/` (React 19,
  TypeScript, Vite, Tailwind v4) + optional `studio/src-tauri/` Tauri v2 shell.

Design invariants unchanged: argv subprocesses only, validated IR before side effects,
provider output treated as data, loopback-only local API, no automatic model downloads,
and no claim of virality prediction. Face tracking, scene analysis and semantic ranking
are now implemented behind explicit capability checks; optional neural weights remain
uninstalled. The desktop shell spawns the backend on a free loopback port and loads the
backend-served SPA.
