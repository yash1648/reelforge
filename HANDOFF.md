# ReelForge handoff — 2026-12-22 (Phase 9)

## Current repository state
Branch `master`, uncommitted work tree, nothing pushed/published. `.venv` isolated Python 3.12.14, `uv.lock` pinned (optional `[studio]` extra added). Read `AGENTS.md` as canonical instructions.

## Implemented and verified (Phases 1.1 – 9)
- **ReelForge Studio Backend** (`src/reelforge/server/{app,projects,schemas,security}.py`, `reelforge studio [--host 127.0.0.1] [--port 8765] [--no-open]`): Versioned `/api/v1` FastAPI backend exposing projects CRUD (safe delete of managed copies only), upload/local import with `ffprobe` validation, HTTP Range video streaming, background job runner + SSE stage stream (`/events`), validated timeline edits + revision history + re-render, quality-gated exports (`auto_published: false`), providers/models/hardware/cache/assets/feedback/settings.
- **Studio API Security**: Loopback-only binding, per-session CSPRNG Bearer token (ephemeral meta-tag injection when serving built SPA same-origin), strict `Host` allowlist (anti-DNS-rebinding), strict `Origin` check (no wildcard CORS), allowlisted artifact serving, symlink/path-traversal rejection, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, zero API keys exposed to frontend JS.
- **ReelForge Studio Frontend** (`studio/`, React 19 + TypeScript + Vite 6 + Tailwind v4 + TanStack Query + Zustand + lucide-react): Dark-first slate/violet workspace with light theme toggle, `prefers-reduced-motion`, keyboard shortcuts (`Space`, `J`/`L`, `Cmd/Ctrl+Z`). 8 real screens: Dashboard, Import & Generate, Jobs (live SSE), Workspace (9:16 video preview + scrubbable multitrack timeline + undo/redo + save/re-render + 8-preset Caption Studio + Creative Inspector + 6-category QA Inspector + genuine `FeedbackStore` review form), Assets, Hardware & Models, Export Center, Settings & Cache. Production build: `studio/dist/` (`index.css 23.50 kB`, `index.js 336.04 kB`, built in `2.24s`).
- **Optional Tauri v2 Desktop Shell** (`studio/src-tauri/`): Minimal config (`core:default` only, strict CSP, no shell/unrestricted fs permissions). `rustc`/`cargo` and `webkit2gtk-4.1` present; full Tauri crate compilation not run in this session (web app remains completely standalone).
- **Bug Fixed via Visual QA**: `src/reelforge/qa.py` now accepts `yuvj420p` alongside `yuv420p` so valid full-range H.264/AAC outputs are no longer falsely rejected as `tech_codecs: critical`. Also fixed `src/reelforge/config.py` to accept all 8 `SUPPORTED_CAPTION_PRESETS`, `QA` tab casing, `h-52` timeline footer clearance, and `preload="metadata"`.
- **Live E2E & Screenshot Evidence** (`scripts/prepare_studio_demo.py`, `evidence/phase9/`): Real 2-reel generation job (`3399ecb75d3d43df9f230865ced4bbf3`, `19.894s`), 9 live Chromium Playwright screenshots (`{"ok": true, "errors": []}`), visually inspected (`01_dashboard.png` – `09_dashboard_narrow.png`). Both reels classify **`verified · 98.8`** (`0` findings, `100%` coverage).

## Launch commands

```sh
# Backend + built SPA (prints ephemeral loopback URL + session token):
.venv/bin/reelforge studio --port 8765

# Dev mode frontend (connects to loopback API):
cd studio && npm run dev
```

## Verification commands

```sh
uv sync --extra dev --extra cuda --extra studio --locked
.venv/bin/ruff format --check src tests scripts
.venv/bin/ruff check src tests scripts
.venv/bin/mypy src
.venv/bin/pytest -q
uv build
(cd studio && npm run build)
```

Latest verified result: `57 resolved`, `65 files formatted`, Ruff clean, Mypy clean (`40 source files`), **`70 passed in 58.99s`**, `dist/reelforge-0.1.0.{tar.gz,whl}` + `studio/dist/` built.

## Remaining blockers
- **Real-world quality acceptance blocked**: No authorized natural human-recorded long-form corpus or genuine human review labels are present locally.
- **60-minute sustained soak test**: Not run in this session.
- **Tauri v2 binary build**: Scaffolded (`studio/src-tauri/`), Rust crate compilation/WebView video smoke test not executed yet.
- True TalkNet/LR-ASD, YuNet ONNX, and BGE/E5/MiniLM ONNX weights remain optional/uninstalled; live YouTube download unverified offline behind OS network-namespace isolation; `codex`/`agy`/`opencode` remain disabled (`authorized=False`).
