# Independent audit — Phase 10 (2026-12-22)

This audit was performed by inspecting source, running the real test suite and
exercising the built package, CLI, Studio API and desktop shell. Previous agent
reports were treated as claims and re-verified. Only findings with concrete
evidence are listed; absence of a finding is not proof of correctness in
code paths that were not exercised.

Baseline at takeover: uncommitted work tree, no Git history, `70 passed`,
Ruff clean, Mypy clean (40 modules), `uv.lock` resolved.

## Confirmed defects and remediation

| # | Severity | Area | Evidence | Remediation | Residual risk |
|---|----------|------|----------|-------------|---------------|
| 1 | High | Packaging | `dist/reelforge-0.1.0.tar.gz` was **450 MB** and contained `studio/node_modules`, the whole `evidence/` corpus and model files; the wheel omitted the built Studio SPA entirely. | Added explicit Hatch `sdist.include` and a `wheel.force-include` of `studio/dist` → `reelforge/studio_dist`. Rebuilt: sdist **260 KB**, wheel **221 KB** with SPA assets. | The SPA is a build artifact tracked in Git; rebuild it with `npm run build` after frontend changes. |
| 2 | High | Repository hygiene | `.gitignore` missed `node_modules/`, Tauri `target/`, media/databases under `evidence/corpus`, and other generated artifacts; no Git history existed at all. | Rewrote `.gitignore`, audited 962 files, committed an 11 MB initial checkpoint containing no media, weights, databases or credentials. | Historical large evidence stays on disk, untracked. |
| 3 | High | Concurrency | Eight concurrent `PUT /timeline` requests lost revisions and crashed with `FileNotFoundError` on the shared `.tmp` staging file (`write_json` used a fixed temp name). | `write_json` now uses a unique PID+UUID temp file and cleans up; timeline read-modify-write guarded by a lock. Regression test `test_concurrent_timeline_edits_record_every_revision` (8/8 revisions persisted). | Other JSON writers are now collision-safe, but cross-process editors of the same file still last-writer-wins. |
| 4 | Medium | Web security | Studio responses had no Content-Security-Policy. | Added a strict CSP (`default-src 'self'`, no `object-src`, `frame-ancestors 'none'`, `base-uri 'none'`). | `style-src` still needs `'unsafe-inline'` for React inline styles. |
| 5 | High | Desktop shell | `src-tauri/src/main.rs` only ran `tauri::generate_context!()`: no backend start, no health check, no port handling, no cleanup. The binary also failed to build (missing icon). | Implemented free loopback port selection, backend spawn, readiness wait, SPA navigation, graceful child kill and Linux `PR_SET_PDEATHSIG`; generated an original icon. Verified: debug binary builds, window renders the Studio SPA, backend answers `/api/v1/health`, and the backend is gone after `SIGKILL` of the desktop process. | Window-state persistence and single-instance behavior are not implemented (no plugin dependencies added). |
| 6 | High | Supply chain | `pip-audit` reported **43 advisories** against Pillow 12.3.0 (fixed 13.0.0). | Raised the pin to `Pillow>=13.0,<14`, relocked to 13.0.0, full suite passes. | One advisory (`CVE-2026-137940`, CWE-190 in `src/_imagingmath.c` `DIV_I`/`MOD_I` on `INT32_MIN / -1` -> `SIGFPE` DoS) has no fixed PyPI release yet (13.0.0 is latest on PyPI). ReelForge does **not** import `PIL.Image` or `PIL.ImageMath`; AST test `test_no_pillow_image_math_attack_surface` enforces that `src/reelforge` imports only `PIL.ImageFont`. Accepted for alpha; monitor for Pillow >13.1.0. |
| 7 | Medium | Documentation | `README.md` claimed "no web UI", "face tracking … not implemented", "URL ingestion disabled" as if Phases 2–9 did not exist. | README rewritten to match verified state; experimental and unavailable capabilities are labelled separately. | Docs can drift; `HANDOFF.md` remains the source of current state. |
| 8 | Low | Desktop media | WebKitGTK plays H.264 video (host has `nvh264dec` and `vulkanh264dec`), but `gst-inspect-1.0` confirms neither `avdec_aac` nor `avdec_h264` is installed (only `aacparse`). | Documented the exact missing system package requirement (`gst-libav` / AAC plugin); no system packages were installed. | Audio in the desktop shell may be silent until AAC plugins are installed by the user. |
| 9 | Medium | AI Director | A live `qwen2.5:3b` run through the compatible API was rejected with "Director referenced unknown or duplicate candidate_id". | Phase 10.1 added compact context preserving original `candidate_id` indices, schema-constrained `candidate_id` and `evidence_segment_indices` enums, stricter `all(...)` segment-overlap validation, aligned prompt (removed misleading `[0]` example), and opt-in single bounded corrective attempt (`--director-correction`, split token/time budget, no unvalidated echo). Verified 10/10 valid on `qwen2.5:3b` at 6,646 ms avg (was 20,383 ms), 250 prompt tokens (was 1,221), 83 completion tokens (was 263). | Small local models can still select suboptimal clips; deterministic baseline remains the default. Invalid outputs are never executed. |
| 10 | High | Temporary storage | Previous 60-min source ingestion failed on the 7.6 GiB `/tmp` tmpfs. | Phase 10.1 added `src/reelforge/storage.py` (`REELFORGE_WORKSPACE` env default for `--root`, `tempfile.tempdir` set to `<workspace>/tmp` in Studio, `FICLONE` CoW snapshot avoiding duplicate bytes where supported, 512 MiB reserve, HTTP `507` on upload space errors, `ENOSPC`/`EDQUOT`/post-snapshot cleanup preserving user media). | Cross-filesystem workspaces without reflink still need free space equal to the source plus 512 MiB reserve. |
| 11 | Medium | Desktop idle efficiency | Phase 10 reported 5.25% idle CPU and ~570 MiB RSS across 4 desktop processes. | Phase 10.1 made `JobsView.tsx` poll only when a job is `running` (`refetchIntervalInBackground: false`). 90s idle profile (20–89s steady window) dropped to **0.46% CPU**, avg **483.9 MiB RSS (261.6 MiB PSS)**, 0 leftover children. | WebKitGTK multi-process RSS floor remains ~230 MiB even at idle; desktop remains experimental. |
| 12 | Medium | Remote ingestion (`yt-dlp`) | `yt-dlp 2026.12.12` exited with code 2 on obsolete `--no-netrc` flag; partial `yt_download/` directories were left behind on cancel/error. | v0.9.1 removed `--no-netrc` (empty isolated `HOME`, `--netrc` off by default), added `on_progress` reporting, partial-file cleanup on any exception, `storage.require_space()` checks, and Studio `YouTube URL` tab requiring explicit rights confirmation. | `PublicIPProxy` is **application-level** egress control, not enforceable OS kernel network-namespace isolation. Do not expose to untrusted users. |
| 13 | Medium | SQLite concurrency | Concurrent first open of `jobs.sqlite` between `create_job()` and `_run_job_bg()` raised `sqlite3.OperationalError: database is locked`. | `Store.__init__` sets `PRAGMA busy_timeout=10000` and checks `journal_mode` before switching to WAL; `create_job()` initializes `Store(app_root)` before spawning the worker thread. | Single-user local API; cross-process writers share WAL locking. |
| 14 | High | YouTube EJS & error opacity | `ingest_remote.py` passed `--no-config --no-config-locations` without `--js-runtimes`, disabling Node.js (`JS runtimes: none`); `yt-dlp[default]` / `yt-dlp-ejs` were not declared in `pyproject.toml`; `process.run()` swallowed stderr so all failures showed `"yt-dlp failed (exit 1)"`; format selector picked 4K AV1 first. | v0.9.2 added `yt-dlp[default]>=2026.12` (`yt-dlp-ejs==0.9.0`), explicit `--js-runtimes` for Deno >=2.3 / Node >=22, `doctor` `youtube_runtime` check, `<=1080p` preferred format selector, `--print after_move:filepath`, and `RemoteIngestError` + sanitized `ingest_diagnostics.json` surfaced in Studio `JobsView`. | Requires Node >=22 or Deno >=2.3 on `PATH`; `PublicIPProxy` remains application-level egress control. |

## Verified good (spot checks, not exhaustive)

- Studio binds loopback only; forged `Host` and cross-site `Origin` are rejected (403);
  missing/wrong bearer token is 401; query tokens are accepted only on read-only
  streaming endpoints.
- Artifact serving is allowlisted; symlinked artifacts are rejected; project IDs are
  hex-validated; project deletion removes only managed copies inside `studio_sources/`.
- HTTP Range: valid ranges return 206 with correct length, malformed/unsatisfiable
  ranges return 416.
- Every subprocess in `src/` uses argv lists (no shell), bounded time/memory/output,
  process-group kill and Linux parent-death signal.
- No `TODO/FIXME`, bare `except:`, `eval`, `exec`, `pickle.load` or string-formatted
  SQL in `src/`.
- `npm audit --omit=dev` (Studio): 0 vulnerabilities.
- Clean wheel install in a fresh venv outside the checkout: CLI, hardware diagnostics,
  cache status, real reel generation, Studio SPA + API auth + Range streaming work.

## Not verified / residual risk

- Natural human-recorded media and genuine human labels are not available; see
  `docs/natural-media-review.md` and the release acceptance matrix. The full 60-minute
  active endurance soak completed in Phase 10.1 (3,610 s, 367 jobs, 0 unexpected,
  0 live children between jobs; see `evidence/phase10_1/soak_summary.json`).
- Opt-in YouTube URL import (`v0.9.1-alpha.0`) is verified live through `yt-dlp` and
  application-level `PublicIPProxy`, **not** OS-kernel network-namespace isolation; see
  `SECURITY.md`.
- YuNet/ONNX embedding/true ASD weights are not installed; active-speaker detection
  remains a lip-motion/audio-energy proxy.
- `import-local` intentionally lets an authenticated local user copy any readable
  local video into managed storage. The API is single-user and loopback-only, but the
  session token is therefore equivalent to local file-read access for video files.
- The session token is printed on stdout at startup and injected into the SPA HTML
  meta tag; it is never placed in a URL by the app, and `Referrer-Policy: no-referrer`
  is set.
