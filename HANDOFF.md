# ReelForge handoff — 2026-12-22 (Phase 10)

## Current repository state
Branch `master`. Git history now exists: `e0e011f` (verified Phases 0–9 baseline,
70 tests) and `f3fe5bc` (Phase 10 hardening). Nothing pushed or published. `.venv`
Python 3.12.14 with `dev`+`studio`+`cuda` extras; `uv.lock` pinned. Read `AGENTS.md`
as canonical instructions and `AUDIT.md`/`RELEASE.md` for Phase 10 findings.

## Completed in Phase 10
- **Independent audit** (`AUDIT.md`): packaging, concurrency, CSP, desktop shell,
  supply chain and documentation defects confirmed and fixed; residual risks recorded.
- **Repository hygiene**: `.gitignore` excludes media, weights, databases, `node_modules`
  and Tauri build output; the built SPA stays tracked. No credentials were found.
- **Packaging**: wheel `dist/reelforge-0.9.0a0-py3-none-any.whl` (221 KB, includes
  `reelforge/studio_dist`), sdist 274 KB (was 450 MB).
- **Clean install verified** in a fresh venv outside the checkout: CLI, doctor,
  hardware, cache, Studio SPA, API auth, Range streaming and a real 2-reel generation.
- **Security tests expanded**: CSP, query-token scope, Range 416, symlink escape,
  invalid upload cleanup, invalid IDs, concurrent timeline edits.
- **ASR precision evidence** (`scripts/evaluate_asr_precision.py`): float32 9.487 s /
  1488 MiB, float16 7.274 s / 954 MiB, int8_float16 4.980 s / 1085 MiB; edit distance
  vs float32 = 0 on the synthetic fixture. **No human reference transcript exists**, so
  no genuine WER is claimed.
- **Desktop shell**: Tauri v2 debug binary compiles (Rust 1.100.1, WebKitGTK 4.1), opens
  the Studio SPA served by its own backend on a free loopback port, and cleans up the
  backend on exit and after `SIGKILL`. H.264 playback verified in WebKitGTK; AAC audio
  needs system GStreamer plugins that are not installed.
- **Sustained workload**: 10.1-minute measured soak, 46 completed / 0 failed / 1
  cancelled, peak RSS 693.9 MiB. **The 60-minute soak is still not run.**
- **Long-form end-to-end**: 5/15/30/60-minute inputs all complete (58/117/166/308 s
  pipeline, NVENC), ASR peak 1.28/1.80/2.54/4.20 GiB.
- **Docs**: README rewritten; `CHANGELOG`, `CONTRIBUTING`, `THIRD_PARTY_NOTICES`,
  `AUDIT`, `RELEASE`, installation, CLI, Studio, API, models, privacy, evaluation and
  troubleshooting docs; CI and dependency-audit workflows added.
- **Version**: `0.9.0-alpha` everywhere (`pyproject`, `__version__`, Studio/Tauri).

## Verification commands and latest results
```sh
uv sync --extra dev --extra studio --extra cuda --locked
.venv/bin/ruff check src tests scripts          # clean
.venv/bin/ruff format --check src tests scripts # 68 files formatted
.venv/bin/mypy src                             # clean, 40 modules
.venv/bin/pytest -q                             # 72 passed
uv build                                       # wheel + sdist
(cd studio && npm run build)                    # production SPA
(cd studio/src-tauri && cargo build)            # desktop debug binary
```
`npm audit --omit=dev`: 0 vulnerabilities. `pip-audit`: one Pillow advisory
(`CVE-2026-137940`) has no fixed release; accepted and monitored.

## Installation / launch
```sh
# Source checkout
uv sync --extra dev --extra studio --locked
.venv/bin/reelforge studio --port 8765

# Built wheel
uv venv /tmp/reelforge-env
uv pip install --python /tmp/reelforge-env/bin/python 'dist/reelforge-0.9.0a0-py3-none-any.whl[studio]'
/tmp/reelforge-env/bin/reelforge studio --port 8765

# Desktop shell (development)
cd studio/src-tauri && cargo build && ./target/debug/reelforge-studio
```

## Remaining blockers
- **Natural-media quality acceptance**: no authorized human-recorded footage or human
  labels locally; needs user-supplied media and a human reviewer.
- **60-minute soak**: only 10.1 minutes measured.
- **Desktop distribution**: no AppImage/Arch package; AAC plugin missing; no window-state
  or single-instance plugin.
- Optional YuNet/embedding/true-ASD weights uninstalled; live YouTube ingestion disabled;
  Codex/AGY/OpenCode runtime adapters remain disabled.

## Next executable step
Run the 60-minute soak (`scripts/soak_phase10.py --duration 3600`) on an idle machine,
then obtain rights-cleared natural footage and a human review pass. Release verdict in
`RELEASE.md`: **NO-GO for stable 1.0**, **GO for a labelled 0.9.0-alpha after owner
approval**.
