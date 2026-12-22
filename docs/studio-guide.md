# Studio user guide

Start it with `.venv/bin/reelforge studio --port 8765` (or the Tauri desktop shell,
which starts its own backend on a free loopback port).

The API is loopback-only and needs the ephemeral session token printed at startup. When
the Studio serves its own SPA, the token is injected into the page; do not share it.

## Screens

1. **Dashboard** — hardware/cache/model state and recent projects.
2. **Import & Generate** — create/select a project, choose **Local File** (upload or
   managed local copy) or **YouTube URL** (HTTPS `youtube.com`/`youtu.be` URL with
   explicit permission confirmation), choose profile, framing, caption preset,
   intensity, encoder, device, provider and reel count, then start a job. Authorized
   YouTube URLs download via isolated `yt-dlp` + DNS-pinned public-IP proxy into the
   configured workspace (`downloads/` cache reused safely), merge with FFmpeg, verify
   with FFprobe, and proceed straight into generation without manual re-import.
3. **Jobs** — live stage updates over SSE, cancel, inspect, open results.
4. **Workspace** — 9:16 preview, scrubbable multitrack timeline, undo/redo, save and
   re-render, caption studio (8 presets), creative inspector, six-category QA inspector,
   and the feedback form.
5. **Assets** — B-roll, music, SFX and overlays with license/provenance metadata.
6. **Hardware & Models** — probes, model registry and install status.
7. **Export Center** — quality-gated bundles; warnings must be acknowledged explicitly.
8. **Settings & Cache** — provider settings (no secrets), cache status and pruning.

## Editing a reel

Open a completed job in Workspace. Timeline edits are validated server-side against the
Creative Timeline IR. Each save appends a revision (last 50 kept) and can be re-rendered;
the QA report is regenerated from the actual rendered file. Invalid layouts, colors or
caption presets are rejected before anything is written.

## Export

Export copies allowlisted artifacts into `.reelforge/exports/…` and writes
`export_manifest.json` with `auto_published: false`. Reels classified
`human_review_required`, `repair_failed`, `rejected` or `unknown` require explicit
acknowledgement. ReelForge never uploads anywhere.

## Keyboard shortcuts

`Space` play/pause, `J`/`L` seek, `Cmd/Ctrl+Z` undo. Reduced-motion respects the OS
setting.

## Troubleshooting

See `docs/troubleshooting.md`.
