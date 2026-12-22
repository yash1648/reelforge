# Release acceptance matrix

Version under consideration: **0.9.0-alpha** (never published). Evidence dates:
2026-12-22. Status values: **PASS** (executed here), **PARTIAL** (limited evidence),
**BLOCKED** (needs user input/media), **NOT RUN**, **UNAVAILABLE** (capability absent).

## Mandatory core gates

| Gate | Status | Evidence |
|---|---|---|
| Clean installation outside the checkout | PASS | Fresh `uv` venv, wheel `[studio]`; CLI, hardware, cache, Studio SPA, API auth, Range streaming, real 2-reel generation |
| Local source generation | PASS | 72 pytest tests; clean-install job `a629c77b…` completed in 37 s |
| Studio API functionality | PASS | `tests/test_studio_api.py` (6 tests) + live curl checks |
| Studio UI functionality | PARTIAL | Phase 9 Playwright evidence (9 screenshots, 0 console errors); not re-run in this session |
| Secure API boundary | PASS | Host/Origin/token/CSP/symlink/traversal/range tests; manual forged-header checks |
| Validated timeline editing | PASS | Revision history, invalid edits rejected, 8 concurrent edits persisted |
| Correct rendering | PASS | FFprobe probes, QA gate, `h264_nvenc`/`libx264` integration tests |
| Quality inspection | PASS | Six-category QA tests and seeded-reel evidence |
| Bounded repair | PASS | Deterministic repair tests + Phase 7 fault-injection corpus evidence |
| Export integrity | PASS | Export gate + manifest (`auto_published: false`) test |
| Resource cleanup | PASS | Process-group kill tests; desktop backend removed on exit and on `SIGKILL` |
| Application resource use | PASS | Backend 1.05 s startup, 0.13 % idle CPU, 85.7 MiB RSS, 0.25 s shutdown; desktop 5.25 % idle CPU, 570 MiB RSS across 4 processes; no leftover backend |
| Sustained workload reliability | PARTIAL | 10.1-min measured soak: 46 completed, 0 failed, 1 cancelled, peak RSS 694 MiB (full 60 minutes not run) |
| Long-form scalability | PASS | Full pipeline on 5/15/30/60-min inputs: 58/117/166/308 s, all exit 0 (`docs/benchmarks.md`) |
| Dependency security | PASS with accepted risk | `pip-audit` 1 remaining Pillow advisory with no fix; `npm audit` 0 |
| Documentation accuracy | PASS | README/AUDIT/RELEASE/HANDOFF/PROGRESS rewritten from verified state |
| License compliance | PASS with review | `THIRD_PARTY_NOTICES.md`; no weights or media redistributed |

## Separate (optional) acceptance

| Capability | Status | Notes |
|---|---|---|
| Natural-media editorial quality | BLOCKED | No authorized human-recorded corpus or human labels available |
| Human review of generated reels | BLOCKED | Needs a human reviewer |
| True active-speaker detection | UNAVAILABLE | Proxy only; ASD weights not installed |
| Neural embedding inference | UNAVAILABLE | Registry exists; weights not installed |
| Neural face detection (YuNet) | UNAVAILABLE | Haar detector works; YuNet weights not installed |
| Live YouTube ingestion | UNAVAILABLE | Disabled; OS-level isolation not verified live |
| Desktop distribution | PARTIAL | Tauri debug binary builds and renders Studio; no AppImage/Arch package; AAC plugin missing |
| Additional runtime providers (Codex/AGY/OpenCode) | UNAVAILABLE | Intentionally disabled |
| Live local LLM Director | PARTIAL | Ollama `qwen2.5:3b` reachable and provider status verified; its plan was rejected by validation on the fixture, deterministic fallback used |

## Distribution artifacts (local build, 2026-12-22)

| Artifact | Size | SHA-256 |
|---|---:|---|
| `reelforge-0.9.0a0-py3-none-any.whl` | 221.7 KB | `2fae7e7b75c26f963bb0d95f005c41d3882dc6806a227f504918add82015cfd3` |
| `reelforge-0.9.0a0.tar.gz` | 276.8 KB | `0989a2c90abe6c6fb7b2b97434a3fde46fc8d1fdfce621c58ffe3f670ea16941` |

These are local `uv build` outputs (not published). Linux desktop packages
(AppImage, Arch `PKGBUILD`) were **not** produced or exercised. The wheel checksum is
reproducible across rebuilds; the sdist checksum changes whenever documentation does.

## Verdict

- Stable **v1.0.0: NO-GO** until natural-media quality, human review, the 60-minute soak
  and desktop distribution are resolved.
- **v0.9.0-alpha / v1.0.0-rc.1: GO** for a labelled pre-release after the owner reviews
  `AUDIT.md` and approves publication. Nothing is pushed or published by this work.
