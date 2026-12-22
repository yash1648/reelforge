# Roadmap

## Completed engineering phases (1.1 – 9, 2026-12-22)

1. **Core Media, CUDA 12 ASR & Hardened Ingestion**: Project-local `[cuda]` extra (`4.855s` cold CUDA vs `12.309s` CPU), opt-in `--allow-remote` YouTube ingestion behind `PublicIPProxy` (application-level egress control).
2. **Universal AI Gateway & AI Director**: `Baseline`, `CompatibleAPI` (DNS-rebinding pinned), live-verified `OllamaProvider` (`qwen2.5:3b`), gated `codex`/`agy`/`opencode`, `InferenceCache`, `DirectorPlan` v1 with visual/speech constraints.
3. **Advanced Highlight Intelligence**: `narrative.py`, `semantic.py` (ONNX registry + `EmbeddingCache` + hierarchical 60-min ranking in `0.1669s`), `multimodal.py`, `feedback.py`, `scheduler.py`.
4. **Visual Intelligence & Virtual Cinematography**: `yunet`/`haar` detector, `KalmanBoxTrack` + ByteTrack association, 7 adaptive layouts, fast downscaled blur (`h264_nvenc` `8.482s -> 3.024s`, 2.80×).
5. **Creative Engine & Audio DSP**: `CreativeTimeline` v2, 8 distinct caption presets (`preset_gallery.png`), `models_mgr.py`, `AssetLibrary`, EBU R128 `loudnorm`.
6. **Autonomous Director Orchestration**: `profiles.py`, `effects.py`, `qc.py`, `bundles.py`, actual timed overlays, `sidechaincompress` music ducking, SFX mixing, multi-clip `xfade`+`acrossfade`, and A/B/C/D live Ollama multi-reel evaluation.
7. **Automated QA & Bounded Self-Repair**: `qa.py` (`qa-policy-v1`, hard-gate overrides, non-fabricated missing scores, EOF `freezedetect` fix), `repair.py` (deduplicated deterministic timeline repairs), `alimiter=limit=0.79:level=0` post-encode compliance, `bundles.py` v2, `audit_job_reels()`, and 13-fixture fault-injection corpus (`10 TP / 0 FP / 0 FN / 3 TN`).
8. **Performance Engineering & Hardware Efficiency**: `hardware.py` (vendor-aware DRI/FFmpeg smoke probes skipping hanging NVIDIA VA-API), CUDA `int8_float16` ASR (`6.007s -> 3.519s`, `-30%` peak RSS), NVDEC+NVENC render fallback (`1.342s` isolated / `1.928s` with ASS), windowed WAV processing (`0.92 MB` constant vs `219.72 MB` at 60m), `scheduler.py` VRAM admission control, `cache_mgr.py` safe LRU/quota eviction.
9. **ReelForge Studio (Web + Optional Tauri v2 Shell)**: Secure loopback-only FastAPI `/api/v1` backend with SSE + HTTP Range streaming, React 19/TS/Tailwind v4 Studio (8 screens, timeline editor with undo/redo, 8 caption presets, 6-category QA, genuine feedback, quality-gated export), live Playwright Chromium E2E (`verified · 98.8`, 0 console errors), `yuvj420p` QA fix, minimal `studio/src-tauri/` scaffold.

## Phase 10 & beyond

10. Acquire/import rights-cleared natural human-recorded long-form footage, run a 60-minute sustained soak test, gather genuine human review labels, calibrate QA thresholds, compile/verify Tauri v2 desktop binary, and evaluate optional YuNet/ONNX/ASD weights.
11. Verify live YouTube ingestion behind OS network-namespace isolation and re-evaluate coding-agent runtime adapters only if terms & tool-free isolation are cleared.
