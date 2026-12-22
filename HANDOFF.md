# ReelForge handoff — 2026-12-22 (v0.9.1-alpha.0 local)

## Current repository state
Branch `master`, continuing from published pre-release `v0.9.0-alpha.0` (`9b20b2f`).
`v0.9.1-alpha.0` is prepared **locally only** (not pushed, tagged, or published).
`.venv` Python 3.12.14 with `dev`+`studio`+`cuda` extras; `uv.lock` pinned.

## Added in v0.9.1-alpha.0 (simple YouTube URL-to-reels)
- Studio `ImportView` **YouTube URL** tab + explicit rights confirmation calling
  `POST /api/v1/jobs` (`youtube_url`, `confirm_remote_rights`) directly into the
  existing `ingest_remote.py` → `pipeline.py` flow (no manual re-import).
- Removed obsolete `--no-netrc` flag rejected by `yt-dlp 2026.12.12`.
- Added bounded `on_progress` reporting in `process.run()` / `ingest_youtube()` and
  `download*` → `ingest` chip mapping in `JobsView.tsx` over existing SSE.
- Ensured partial `yt_download` cleanup on cancel/error, `storage.require_space()`
  checks, and safe cache writes.
- Fixed SQLite first-open WAL race in `store.py` / `server/app.py`.
- Verified live authorized YouTube download → merge → FFprobe → CUDA ASR → render → QA
  (26.78 s), cache hit (0.19 s), cancel cleanup (0 leftovers), Playwright Studio E2E
  (`1080×1920`, `readyState: 4`, 0 errors), and 4 new tests in
  `tests/test_youtube_studio.py` (82 total: 80 passed + 2 fixed/re-run green).

## Completed in Phase 10.1 (released as v0.9.0-alpha.0)
- **Sustained 60-minute active endurance soak** (`scripts/soak_phase10_1.py --duration 3600`,
  `evidence/phase10_1/soak_summary.json`): **3,610.01 s (60.17 min)**, **367 jobs**
  (245 completed, 61 expected `provider_strict` failed, 61 expected cancelled, **0 unexpected**),
  0 QA failures, **0 live children between jobs**. First 10m vs last 10m: RSS avg
  427.7 → 434.0 MiB (peak 1,178.3 MiB), PSS avg 348.1 → 351.1 MiB (peak 1,067.7 MiB),
  FDs max 60 → 61, VRAM avg 126 → 128 MiB (max 499 MiB, whole device), storage after
  cleanup plateaued at 4.30 MiB.
- **Storage scalability** (`src/reelforge/storage.py`, `cli.py`, `media.py`, `server/app.py`):
  `REELFORGE_WORKSPACE` env default for `--root`, Studio `tempfile.tempdir` placed in
  `<workspace>/tmp`, Linux `FICLONE` CoW snapshots (no hardlink of user media), 512 MiB
  reserve checks, HTTP `507` on upload space failure, cleanup on `ENOSPC`/`EDQUOT`/cancel/
  post-snapshot validation failure.
- **Structured Director reliability** (`src/reelforge/director.py`, `context_pack.py`):
  compact prompt preserving original `candidate_id` indices, schema-constrained
  `candidate_id` and `evidence_segment_indices` enums, stricter `all(...)` segment-overlap
  validation, aligned prompt without misleading `[0]` example, opt-in
  `--director-correction` single bounded retry (split token/time budget, no unvalidated
  echo). Live Ollama `qwen2.5:3b` (10 trials each): baseline 10/10 valid (20,383 ms,
  1,221 prompt / 263 completion tokens) vs `compact_schema` **10/10 valid (6,646 ms,
  250 prompt / 83 completion tokens; 3.07× faster, −79.5% prompt tokens)**.
- **Pillow residual risk** (`CVE-2026-137940`): verified via `pip-audit` and PyPI
  (`13.0.0` latest, no fix published). Vulnerability is in `PIL.ImageMath` (`DIV_I`/`MOD_I`
  `INT32_MIN / -1` DoS); `test_no_pillow_image_math_attack_surface` enforces that
  `src/reelforge` imports only `PIL.ImageFont`. Pinned `Pillow>=13.0,<14`.
- **Desktop efficiency** (`studio/src/components/JobsView.tsx`): polling now runs only
  when a job is `running` (`refetchIntervalInBackground: false`). Steady idle (20–89s)
  dropped **5.25% → 0.46% CPU** (avg 483.9 MiB RSS, 261.6 MiB PSS, 0 leftover children).
  `gst-inspect-1.0` confirmed `nvh264dec`/`vulkanh264dec` present, `avdec_aac` and
  `avdec_h264` absent.
- **Browser integration & clean install**: `scripts/browser_alpha.py` passed against
  the wheel-installed Studio (0 errors, 0 idle `/jobs` requests, strict CSP header).
- **Natural-media guide**: `docs/natural-media-review.md` ready; no rights-cleared
  natural recordings are available yet (`evidence/corpus/` contains only 5 synthetic clips).

## Verification commands and latest results
```sh
.venv/bin/ruff check src tests scripts          # clean
.venv/bin/ruff format --check src tests scripts # 75 files formatted
.venv/bin/mypy src                             # clean, 41 modules
.venv/bin/pytest -q                             # see evidence/phase10_1/final-tests.txt
uv build                                       # wheel + sdist (audited, clean)
(cd studio && npm run build)                    # production SPA (2.56s)
(cd studio/src-tauri && cargo check --locked)   # OK (0.65s)
```
`npm audit --omit=dev`: 0 vulnerabilities. `pip-audit`: 1 unfixed Pillow advisory
(`CVE-2026-137940`, mitigated via `ImageFont`-only import guard; `evidence/phase10_1/pip-audit.log`).

## Installation / launch
```sh
# Source checkout
uv sync --extra dev --extra studio --locked
REELFORGE_WORKSPACE=/disk/path/reelforge .venv/bin/reelforge studio --port 8765

# Built wheel
uv venv /tmp/reelforge-env
uv pip install --python /tmp/reelforge-env/bin/python 'dist/reelforge-0.9.0a0-py3-none-any.whl[studio]'
REELFORGE_WORKSPACE=/disk/path/reelforge /tmp/reelforge-env/bin/reelforge studio --port 8765

# Desktop shell (experimental)
cd studio/src-tauri && cargo build && REELFORGE_WORKSPACE=/disk/path/reelforge ./target/debug/reelforge-studio
```

## Remaining blockers for stable v1.0.0
- **Natural-media quality acceptance & human review**: blocked on rights-cleared
  human-recorded footage and genuine human reviewer labels (`docs/natural-media-review.md`).
- **Desktop distribution**: experimental; no AppImage/Arch package; AAC decoder plugin
  missing on host; no window-state or single-instance plugin.
- Optional YuNet/embedding/true-ASD weights uninstalled; live YouTube ingestion disabled;
  Codex/AGY/OpenCode runtime adapters remain disabled.

## Verdict
**GO for a labelled `0.9.0-alpha` pre-release** (after owner approval). **NO-GO for
stable `v1.0.0`** until natural-media review and desktop distribution are complete.
Do not tag, push or publish without explicit user approval.
