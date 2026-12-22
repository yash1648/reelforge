# Progress — 2026-12-22

Phases 0–9 were implemented and locally verified (see the baseline checkpoint
`e0e011f`). Phase 10 (`f3fe5bc`) and Phase 10.1 (`9b20b2f`, published as
`v0.9.0-alpha.0` pre-release) are complete. `v0.9.1-alpha.0` (minimal YouTube
URL-to-reels in Studio) is prepared **locally only** (not pushed or published).

## v0.9.1-alpha.0 (local, unpublished)
- Reused existing `ingest_remote.py` (`yt-dlp` + DNS-pinned `PublicIPProxy`),
  `pipeline.py`, and Studio SSE infrastructure for one-step YouTube URL → reels.
- Removed obsolete `--no-netrc` flag rejected by `yt-dlp 2026.12.12`.
- Added live download progress callbacks, partial-file cleanup on cancel/error,
  workspace disk-space checks, and SQLite first-open WAL race fix.
- Added `tests/test_youtube_studio.py` (4 tests); verified live download → render → QA
  (26.78 s), cache hit (0.19 s), cancel cleanup (0 leftovers), and Playwright Studio
  E2E (`1080×1920`, `readyState: 4`, 0 errors).

## Phase 10 completed
- **Independent audit**: 8 confirmed defects (2 high-severity packaging, concurrency,
  1 high desktop, 1 high supply chain, plus CSP and documentation) fixed; residual
  risks in `AUDIT.md`.
- **Packaging**: wheel 221 KB with Studio SPA; sdist 274 KB (was 450 MB).
- **Clean installation** in a fresh venv: CLI, Studio, API auth, Range streaming and a
  real 2-reel generation verified.
- **Tests**: 70 → **72 passed**; Ruff clean; Mypy clean (40 modules); `npm audit` 0;
  `pip-audit` 1 accepted unfixed Pillow advisory.
- **Security**: CSP added; Host/Origin/token/traversal/symlink/Range/upload/concurrency
  paths covered by tests; query tokens limited to read-only streams.
- **ASR precision**: measured float32 / float16 / int8_float16 (9.487 / 7.274 /
  4.980 s); transcript edit distance 0 on the synthetic fixture; genuine WER remains
  unavailable without a human reference.
- **Desktop**: Tauri v2 debug binary builds, renders the Studio SPA, supervises the
  backend on a free loopback port and cleans it up on exit/SIGKILL. H.264 playback
  verified under WebKitGTK.
- **Endurance**: 10.1-minute measured soak (46 completed, 0 failed, 1 cancelled,
  peak RSS 693.9 MiB). The 60-minute soak is still pending.
- **Long-form scalability**: 5/15/30/60-minute full pipeline runs completed in
  58/117/166/308 s with CUDA ASR and NVENC.
- **Presentation and governance**: README with real screenshots, CHANGELOG,
  CONTRIBUTING, THIRD_PARTY_NOTICES, AUDIT, RELEASE acceptance matrix, installation /
  CLI / Studio / API / models / privacy / evaluation / troubleshooting docs, CI and
  dependency-audit workflows, version `0.9.0-alpha`.

## Phase 10.1 completed (2026-12-22)
- **60-minute active endurance soak**: 3,610.01 s (60.17 min), 367 jobs (245 completed,
  61 expected strict failures, 61 expected cancellations, 0 unexpected, 0 QA failures,
  0 live children between jobs). RSS avg 427.7 → 434.0 MiB, PSS avg 348.1 → 351.1 MiB,
  FDs max 61, storage after cleanup plateaued at 4.30 MiB (`evidence/phase10_1/soak_summary.json`).
- **Storage scalability**: `REELFORGE_WORKSPACE`, Studio `tempfile.tempdir` on workspace
  disk, Linux `FICLONE` CoW snapshots, 512 MiB reserve, HTTP `507` on upload space
  failure, cleanup on `ENOSPC`/`EDQUOT`/cancel/post-snapshot validation failure.
- **Structured Director reliability**: compact context preserving original IDs,
  schema-constrained `candidate_id` + `evidence_segment_indices` enums, strict `all(...)`
  overlap validation, aligned prompt, opt-in `--director-correction` bounded retry. Live
  Ollama `qwen2.5:3b`: **10/10 valid, 6,646 ms avg (3.07× faster), 250 prompt / 83 completion tokens**.
- **Pillow residual risk**: `CVE-2026-137940` confirmed in `PIL.ImageMath` only, no
  fixed release above `13.0.0`; AST guard ensures only `PIL.ImageFont` is imported.
- **Desktop efficiency**: idle CPU dropped **5.25% → 0.46%** (483.9 MiB RSS / 261.6 MiB PSS)
  by gating `JobsView` polling to active jobs. `gst-inspect-1.0` confirmed `avdec_aac` /
  `avdec_h264` absent on host.
- **Clean-install browser integration**: `scripts/browser_alpha.py` passed (0 errors,
  0 idle `/jobs` requests, strict CSP).
- **Natural-media guide**: `docs/natural-media-review.md` prepared; external dependency
  remains blocked on user-supplied authorized footage.

## Open / remaining blockers
- Natural-media editorial quality and human review: **blocked** (no authorized corpus
  or labels).
- Desktop distribution (AppImage/Arch package, AAC plugins, window state /
  single-instance): **experimental / partial**.
- Optional model weights (YuNet/BGE/ASD), live YouTube ingestion and runtime agent
  adapters: **unchanged/unavailable**.

## Assessment
**GO** for a labelled `0.9.0-alpha` pre-release (after owner approval); **NO-GO** for a
stable `v1.0.0` until natural-media review and desktop distribution are resolved. See `RELEASE.md`.
