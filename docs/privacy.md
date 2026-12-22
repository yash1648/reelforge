# Privacy

ReelForge is local-first by design.

## What stays on your machine

- Source media, managed copies, transcripts, timelines, rendered reels and QA reports.
- Studio project metadata, asset library and editorial feedback (SQLite + JSON files).
- ASR, embedding and provider caches.
- Settings; API keys are read from environment variables and never persisted.

## What leaves your machine

Nothing by default. Outbound connections happen only when you explicitly opt in:

- `--allow-remote` YouTube ingestion (disabled by default; application-level proxy
  controls, not a verified OS sandbox).
- `--allow-remote-api` for an HTTPS compatible provider endpoint.
- Your own package manager during installation.

## Telemetry and retention

No telemetry, no analytics, no crash upload. There is no automatic deletion: job
directories and caches remain until you prune or delete them
(`reelforge cache prune`, or remove `.reelforge`).

## Local API

The Studio API binds to loopback only, requires a per-session bearer token, validates
`Host` and `Origin`, and serves only allowlisted artifacts. The token is printed at
startup and injected into the SPA HTML. Treat it as a secret; anyone with it can act as
you for that session, including importing readable local video files.

## Evaluation media

Never publish private or unlicensed media, transcripts, embeddings or model outputs
derived from someone else's content. Evidence committed to this repository contains
synthetic fixtures and small JSON/PNG reports only; large media is git-ignored.
