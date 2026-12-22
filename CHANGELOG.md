# Changelog

All notable changes to ReelForge. Versions are local development checkpoints; nothing
here has been published to a package index or a public release page.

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
