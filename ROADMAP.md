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

## Phase 10 (release preparation, 2026-12-22)

10. **Production hardening and validation** (checkpoint `f3fe5bc`):
    - Independent audit and fixes (packaging, concurrency, CSP, desktop shell,
      supply chain) — `AUDIT.md`.
    - Clean wheel installation and Studio verification outside the checkout.
    - ASR precision measurements and long-form scalability (5–60 min).
    - 10.1-minute sustained soak; desktop Tauri binary built and rendered.
    - Release acceptance matrix and `0.9.0-alpha` versioning — `RELEASE.md`.
    - **Phase 10.1 closure (2026-12-22)**: full 60.17-min active endurance soak (367 jobs,
      0 unexpected, flat RSS/PSS/FDs/storage), `REELFORGE_WORKSPACE` + `FICLONE` CoW
      storage checks + HTTP 507, compact schema-constrained Director (10/10 valid, 3.07×
      faster, −79.5% prompt tokens), Pillow `CVE-2026-137940` reassessment + AST guard,
      desktop idle CPU 5.25% → 0.46%, clean-install browser pass, and
      `docs/natural-media-review.md`.
    - **Still open for v1.0.0**: natural-media corpus, human review labels,
      AppImage/Arch packaging, AAC GStreamer plugins, optional model weights, verified
      YouTube ingestion behind OS isolation.

## Beyond Phase 10

11. Acquire/import rights-cleared natural human-recorded long-form footage, gather
    genuine human review labels and calibrate QA thresholds toward a stable `v1.0.0`.
12. Complete desktop distribution (AAC playback guidance, packaging, window state /
    single-instance) if desktop leaves experimental status.
13. Re-evaluate coding-agent runtime adapters only if terms and tool-free isolation
    are cleared.

