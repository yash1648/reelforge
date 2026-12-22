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
| 6 | High | Supply chain | `pip-audit` reported **43 advisories** against Pillow 12.3.0 (fixed 13.0.0). | Raised the pin to `Pillow>=11,<14`, relocked to 13.0.0, full suite passes. | One advisory (`CVE-2026-137940`) has no fixed release yet; accepted and monitored. |
| 7 | Medium | Documentation | `README.md` claimed "no web UI", "face tracking … not implemented", "URL ingestion disabled" as if Phases 2–9 did not exist. | README rewritten to match verified state; experimental and unavailable capabilities are labelled separately. | Docs can drift; `HANDOFF.md` remains the source of current state. |
| 8 | Low | Desktop media | WebKitGTK plays the generated H.264/AAC reel (readyState 4, 1080×1920, advancing clock), but the host GStreamer install has no AAC decoder. | Documented the exact missing system package requirement; no system packages were installed. | Audio in the desktop shell may be silent until `gst-libav`/AAC plugins are installed by the user. |
| 9 | Medium | AI Director | A live `qwen2.5:3b` run through the compatible API was reachable, but its plan was rejected with "Director referenced unknown or duplicate candidate_id". Deterministic fallback completed the job; strict mode failed with that error. | Documented honestly. No retry/repair loop was added because it cannot be quality-validated here; validation rejecting invalid model output is correct behavior. | Local small models may often produce unusable plans; LLM-assisted editing is best-effort, the baseline is the supported default. |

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

- Natural human-recorded media, genuine human labels and a full 60-minute soak are
  not available; see the release acceptance matrix.
- Live YouTube ingestion remains disabled and unverified behind OS-level isolation.
- YuNet/ONNX embedding/true ASD weights are not installed; active-speaker detection
  remains a lip-motion/audio-energy proxy.
- `import-local` intentionally lets an authenticated local user copy any readable
  local video into managed storage. The API is single-user and loopback-only, but the
  session token is therefore equivalent to local file-read access for video files.
- The session token is printed on stdout at startup and injected into the SPA HTML
  meta tag; it is never placed in a URL by the app, and `Referrer-Policy: no-referrer`
  is set.
