# Security model (updated Phase 10, 2026-12-22)

ReelForge is a single-user local CLI, not a multi-tenant service or a hardened decoder sandbox. Only process media you are authorized to use. Do not bypass platform restrictions or access controls.

## Subprocess & Media Controls
All external programs receive argv arrays, never a shell. Local ingestion restricts `-protocol_whitelist file` and `-format_whitelist`, copies and re-probes persistent bytes, and enforces size/duration/resolution limits. Generated job IDs and fixed basenames prevent path traversal; symlink escapes are rejected. CLI runs under `umask 077`. Cancellation kills process groups; Linux `PR_SET_PDEATHSIG` and `RLIMIT_FSIZE` apply before exec.

## Remote Ingestion Boundary (Opt-In `--allow-remote`)
Remote ingestion is fail-closed (`allow_remote=False`) by default. When explicitly enabled for authorized YouTube URLs (`src/reelforge/ingest_remote.py`), ReelForge validates HTTPS scheme, exact host allowlist, and 11-char video ID, disables `yt-dlp` configs/hooks/netrc/playlists, forces `--downloader native`, exports `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` to a local `PublicIPProxy`, pins connections to validated globally routable IPv4/IPv6 addresses, and verifies downloaded media via `ffprobe`.
**Important boundary**: proxy flags and environment variables are **application-level** egress controls, not OS kernel network-namespace isolation. A compromised extractor could ignore proxy settings unless wrapped in an OS-level network namespace/sandbox (e.g., `bwrap`/`unshare` with slirp/socket proxy). Do not expose `--allow-remote` to untrusted users.

## Provider, Director & Cache Controls
- `CompatibleAPI`: loopback `http://127.0.0.1`/`::1` by default. Remote HTTPS requires `--allow-remote-api`, no URL credentials/redirects/env proxies, and routes through `PublicIPProxy` to eliminate DNS rebinding TOCTOU. API keys are read from env vars (`api_key_env`), never stored in config/SQLite/logs.
- `OllamaProvider`: loopback only; never auto-starts server or pulls models.
- `codex`, `agy`, `opencode`: disabled (`authorized=False`) pending usage-terms and tool-free isolation verification.
- `DirectorPlan` v1: validates candidate IDs, overlapping `evidence_segment_indices`, finite ±2s frame-quantized bounds, non-overlapping clips, speech-safe `trim_leading_silence_us`, and rejects executable FFmpeg/shell syntax. Unsupported suggestions are recorded as non-rendered metadata.
- `InferenceCache` & `EmbeddingCache`: `0o700` dirs, `0o600` files, symlink checks, endpoint scoping (for `InferenceCache`), UUID temp files, size bounds, `allow_pickle=False`, and explicit invalidation/clear support.
- `repair.py` & `qa.py`: Self-repair mutates strictly typed/validated `CreativeTimeline` fields and never generates arbitrary FFmpeg expressions, shell commands, or executable code. Publishing manifests always record `auto_published: false`.
- `cache_mgr.py` & `hardware.py`: Cache pruning only operates on allowlisted cache subdirectories (`cache`, `inference_cache`, `embedding_cache`, `downloads`), strictly rejects symlinks and path escapes, and never evicts `jobs/`. Hardware smoke probes use bounded `timeout=5` and skip NVIDIA render nodes for VA-API.
- **Studio Local API** (`src/reelforge/server/`): Loopback-only (`127.0.0.1`/`localhost`/`::1`), per-session CSPRNG Bearer token (timing-safe `hmac.compare_digest`), strict `Host` allowlist (DNS-rebinding defense), strict `Origin` check (no wildcard CORS), allowlisted artifact basenames, safe symlink/traversal rejection, security response headers (`nosniff`, `DENY`, `no-referrer`, strict Content-Security-Policy), and zero plaintext secrets exposed to frontend JavaScript. Query-string tokens are accepted only on read-only streaming endpoints. Tauri v2 desktop capabilities restrict permissions strictly to `core:default` with CSP and no shell/unrestricted filesystem access; the Rust shell spawns the backend on a free loopback port and sets Linux `PR_SET_PDEATHSIG` so the backend cannot outlive the desktop process.

Report issues privately to the repository owner; no public security contact has been configured or invented.
