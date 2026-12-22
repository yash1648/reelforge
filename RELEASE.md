# Release acceptance matrix

Version under consideration: **0.9.2-alpha.0** (PEP 440 `0.9.2a0` / SemVer `0.9.2-alpha.0`).
Evidence date: 2026-12-22. Status values:
**PASS** (executed here), **PARTIAL** (limited evidence), **BLOCKED** (needs user
input/media), **UNAVAILABLE** (capability absent).

## Mandatory core gates

| Gate | Status | Evidence |
|---|---|---|
| Clean installation outside the checkout | PASS | Fresh `uv` venv with `reelforge-0.9.2a0-py3-none-any.whl[studio]` (`yt-dlp==2026.12.12`, `yt-dlp-ejs==0.9.0`, `doctor` `youtube_runtime`); Studio dashboard, `Local File` and `YouTube URL` tabs verified via Playwright |
| Local source generation | PASS | **85 pytest tests** passing (`tests/test_studio_api.py`, `tests/test_youtube_studio.py`, `tests/test_alpha_closure.py`, etc.) |
| Studio API functionality | PASS | `tests/test_studio_api.py` + `tests/test_youtube_studio.py` + sanitized `ingest_diagnostics.json` exposure |
| Studio UI functionality | PASS | Live Playwright Chromium E2E verified `Local File` and `YouTube URL` tabs, classified failure diagnostics UI (`has_url: False`), SSE progress, and `1080×1920` reel preview (`readyState: 4`, 0 errors) |
| Secure API boundary | PASS | Host/Origin/token/CSP/symlink/traversal/range tests; HTTP 507 on upload space exhaustion |
| Validated timeline editing | PASS | Revision history, invalid edits rejected, 8 concurrent edits persisted |
| Correct rendering | PASS | FFprobe probes, QA gate, `h264_nvenc`/`libx264` integration tests |
| Quality inspection | PASS | Six-category QA tests; 0 QA failures across 245 completed soak jobs |
| Bounded repair | PASS | Deterministic repair tests + Phase 7 fault-injection corpus evidence |
| Export integrity | PASS | Export gate + manifest (`auto_published: false`) test |
| Resource cleanup | PASS | Process-group kill tests; 0 live children between 367 soak jobs; desktop backend removed on exit and `SIGKILL` |
| Application resource use | PASS | Backend 1.05 s startup, 0.13% idle CPU, 85.7 MiB RSS, 0.25 s shutdown; desktop steady idle (20–89 s) **0.46% CPU** (was 5.25%), avg **483.9 MiB RSS / 261.6 MiB PSS** across 4 processes (`evidence/phase10_1/desktop_profile.json`) |
| Sustained workload reliability | PASS | **60.17 min (3,610.01 s)** active soak (`scripts/soak_phase10_1.py`): **367 jobs** (245 completed, 61 expected strict failures, 61 expected cancellations, **0 unexpected**); RSS avg 427.7 → 434.0 MiB, PSS avg 348.1 → 351.1 MiB, FDs max 60 → 61, storage plateau 4.30 MiB (`evidence/phase10_1/soak_summary.json`) |
| Long-form scalability | PASS | Full pipeline on 5/15/30/60-min inputs: 58/117/166/308 s (`docs/benchmarks.md`); `REELFORGE_WORKSPACE`, `FICLONE` CoW snapshot, 512 MiB reserve, `<workspace>/tmp` scratch |
| Dependency security | PASS with accepted risk | `pip-audit`: 1 unfixed Pillow advisory (`CVE-2026-137940`, `PIL.ImageMath` only; AST test enforces `ImageFont`-only import; `evidence/phase10_1/pip-audit.log`); `npm audit --omit=dev`: 0 vulnerabilities |
| Documentation accuracy | PASS | `README`/`AUDIT`/`RELEASE`/`HANDOFF`/`PROGRESS`/`ROADMAP`/`CHANGELOG`/`docs/natural-media-review.md` updated from verified Phase 10.1 evidence |
| License compliance | PASS with review | `THIRD_PARTY_NOTICES.md`; no weights or media redistributed |

## Separate (optional) acceptance

| Capability | Status | Notes |
|---|---|---|
| Natural-media editorial quality | BLOCKED | No authorized human-recorded corpus or human labels available (`docs/natural-media-review.md`) |
| Human review of generated reels | BLOCKED | Needs a human reviewer |
| True active-speaker detection | UNAVAILABLE | Proxy only; ASD weights not installed |
| Neural embedding inference | UNAVAILABLE | Registry exists; weights not installed |
| Neural face detection (YuNet) | UNAVAILABLE | Haar detector works; YuNet weights not installed |
| YouTube URL import (opt-in) | PASS (application-level egress control) | `yt-dlp[default]>=2026.12` (`yt-dlp-ejs==0.9.0`), explicit Node >=22 / Deno >=2.3 `--js-runtimes`, `<=1080p` format preference (`399+258` on 4K `aqz-KE-bpKQ`), `--print after_move:filepath`, classified `RemoteIngestError` + sanitized diagnostics. Verified across 19s (`jNQXAC9IVRw`), 14.8m (`eRsGyueVLvQ`), and 18.7m (`aircAruvnKk`) videos + failure/cancel cleanup. **Not** OS-kernel network-namespace isolation; original failing URL from `b215c7810c5f` was not persisted so not claimed resolved for that URL. |
| Desktop distribution | PARTIAL (experimental) | Tauri debug binary builds and idles at 0.46% CPU; no AppImage/Arch package; host missing `avdec_aac` (`gst-libav`) |
| Additional runtime providers (Codex/AGY/OpenCode) | UNAVAILABLE | Intentionally disabled (`authorized=False`) |
| Live local LLM Director | PASS (bounded, opt-in) | Ollama `qwen2.5:3b`: `compact_schema` **10/10 valid**, avg 6,646 ms (was 20,383 ms), 250 prompt tokens (was 1,221), 83 completion tokens (was 263). Baseline deterministic mode remains the supported default. |

## Explicitly excluded from 0.9.2-alpha.0

- OS-kernel network-namespace isolation for remote downloads (`PublicIPProxy` is application-level only; do not expose to untrusted users)
- True neural active-speaker detection
- Uninstalled neural models (YuNet, ONNX embeddings, ASD)
- Unauthorized coding-agent runtime providers (`codex`, `agy`, `opencode`)
- Desktop AppImage / Arch packages (desktop shell remains experimental; web Studio is the primary supported interface)

## Distribution artifacts (local build, 2026-12-22)

| Artifact | Size | SHA-256 |
|---|---:|---|
| `reelforge-0.9.2a0-py3-none-any.whl` | 233,671 B | `7e84414775d9b768dbc2bdb8463204b086e10cffa732d60c43da09660b51a45f` |
| `reelforge-0.9.2a0.tar.gz` | 300,411 B | `53302eebd2c9c7abf3eea9c6fc7214e9f1c093eaf37e16157c31ea3de3c48bd9` |

Both artifacts audited: 0 media files, 0 model weights, 0 secrets, 0 databases, 0 `node_modules` entries; SPA included (3 entries). Checksums also recorded in `evidence/phase10_1/SHA256SUMS-0.9.2a0.txt`.

## Verdict

- Stable **v1.0.0: NO-GO** until natural-media editorial evaluation, genuine human review
  and desktop distribution requirements are resolved.
- Public **v0.9.2-alpha.0: GO** for a labelled pre-release (web Studio as primary supported
  interface; not published to PyPI or AUR).
