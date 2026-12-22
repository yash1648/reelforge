# Changelog

All notable changes to ReelForge. Versions are local development checkpoints; nothing
here has been published to a package index or a public release page.

## [0.9.2-alpha.0] — 2026-12-22 (local, unpublished)

### Added
- Project-local `yt-dlp[default]>=2026.12` (including `yt-dlp-ejs==0.9.0`) in
  `pyproject.toml` and `uv.lock`.
- `reelforge doctor` now reports `youtube_runtime` (`yt-dlp` path/version,
  `yt-dlp-ejs`, and detected Deno/Node.js runtime).
- Explicit JS runtime wiring (`--js-runtimes deno:...` or `node:...` for Node >=22)
  under `--no-config --no-config-locations` so YouTube EJS challenge solving works
  reproducibly without reading global `/etc/yt-dlp.conf`.
- Documented `--print after_move:filepath` post-merge file detection and `<=1080p`
  preferred format selector.
- Classified `RemoteIngestError` error reporting (`ingest_diagnostics.json`) with
  sanitized diagnostic details expandable in Studio `JobsView`.
- Targeted tests for JS runtime detection, error classification, diagnostic
  sanitization, and Studio diagnostics exposure (`tests/test_youtube_studio.py`).

## [0.9.1-alpha.0] — 2026-12-22 (GitHub pre-release)

### Added
- Minimal YouTube URL-to-reels workflow in Studio (`ImportView` **YouTube URL** tab
  with rights confirmation, `POST /api/v1/jobs` `youtube_url` +
  `confirm_remote_rights`), reusing existing `ingest_remote.py` (`yt-dlp` + DNS-pinned
  `PublicIPProxy`), `pipeline.py`, and SSE job progress.
- Optional `on_progress` callback in `process.run()` and `ingest_youtube()` for live
  download status (`download starting`, `%`, `verifying`, `(cached)`) surfaced over
  existing SSE stage updates.
- Targeted integration tests in `tests/test_youtube_studio.py` (4 tests).

### Fixed
- Removed obsolete `--no-netrc` flag rejected by `yt-dlp 2026.12.12` (exit 2).
- `ingest_youtube()` now cleans up `yt_download` on any exception/cancel, uses
  `storage.require_space()` with actionable `REELFORGE_WORKSPACE` errors, and checks
  disk space/cleans temp files when caching downloads.
- Fixed SQLite first-open lock race between `create_job()` and `_run_job_bg()` by
  setting `PRAGMA busy_timeout=10000`, checking `journal_mode` before switching to WAL,
  and initializing `Store(app_root)` before spawning the job thread.
- Verified live YouTube download → FFmpeg merge → FFprobe → CUDA ASR → highlight →
  render → QA (26.78 s), cache hit (0.19 s), cancel cleanup (0 leftovers), and full
  Playwright Studio E2E (`1080×1920`, `readyState: 4`, 0 errors).

## [0.9.0-alpha] — 2026-12-22 (Phase 10.1 alpha closure)

### Added
- `src/reelforge/storage.py`: `REELFORGE_WORKSPACE` default for `--root`, Studio
  `tempfile.tempdir` placed inside `<workspace>/tmp`, Linux `FICLONE` CoW snapshots with
  512 MiB reserve checks, and cleanup on `ENOSPC`/`EDQUOT`/cancel.
- Opt-in `--director-correction` (`director_correction` in Studio API) for a single
  bounded corrective retry within the same token and timeout budget.
- AST guard test (`test_no_pillow_image_math_attack_surface`) ensuring `src/reelforge`
  imports only `PIL.ImageFont`, isolating `CVE-2026-137940` (`PIL.ImageMath`).
- `docs/natural-media-review.md` import and human-review guide.
- Phase 10.1 evidence: 60.17-min active soak (367 jobs, 0 unexpected), live Director
  trials (10/10 valid, 3.07× faster), desktop idle profile (0.46% CPU), clean-install
  browser integration pass, clean `pip-audit` log.

### Fixed
- Compact Director prompt/schema aligned with `candidate_id` and
  `evidence_segment_indices` enums and stricter `all(...)` segment-overlap validation.
- `media.ingest()` now removes partial destination files on post-snapshot validation
  failure; Studio upload returns HTTP `507` on insufficient workspace storage.
- `JobsView.tsx` now polls `/api/v1/jobs` only while a job is running and disables
  background polling (desktop steady idle CPU 5.25% → 0.46%).
- Package versions aligned to PEP 440 `0.9.0a0` / SemVer `0.9.0-alpha.0`.

## [0.9.0-alpha] — 2026-12-22 (Phase 10 release preparation)

### Added
- Explicit package build targets: the wheel now ships the built Studio SPA
  (`reelforge/studio_dist`), and the sdist contains only source, tests, scripts, docs and
  the SPA (260 KB instead of 450 MB).
- Strict Content-Security-Policy on all Studio responses.
- Tauri desktop shell now selects a free loopback port, starts the local backend, waits
  for readiness, loads the Studio SPA, kills the backend on exit and sets
  `PR_SET_PDEATHSIG` so the backend cannot outlive a killed desktop process.
- Original application icon for the desktop shell.
- Regression tests for concurrent timeline edits, Range errors, symlink escapes,
  invalid uploads, query-token scope and CSP.
- `AUDIT.md`, `RELEASE.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md` and expanded
  documentation.
- CI workflows for lint, types, tests, frontend build, packaging and dependency audit.

### Fixed
- `write_json` used a fixed `.tmp` staging name; concurrent writers collided and could
  raise `FileNotFoundError`. Temp names are now unique per process and call.
- Studio timeline edits are serialized so concurrent `PUT /timeline` requests no longer
  lose revisions.
- Pillow upgraded from 12.3.0 (43 advisories) to 13.0.0.
- Studio static asset resolution works both from a wheel and from a source checkout.
- `.gitignore` now excludes `node_modules`, Tauri build output, evidence media,
  databases and model weights while keeping the built SPA.
- README no longer claims the project has no web UI, face tracking or remote ingestion
  machinery that later phases implemented.

## [0.1.0] — Phases 0–9

Initial local implementation: media ingestion, ASR, ranking, vision/reframing, creative
timeline, captions, audio DSP, rendering, QA/repair, scheduler/cache, Studio API and React
frontend, optional Tauri scaffold. See `PROGRESS.md` and `ROADMAP.md`.
