# ReelForge

<p align="center">
  <img src="studio/src-tauri/icons/icon.png" width="96" alt="ReelForge icon" />
</p>

Local-first, inspectable long-video → vertical-clip engine with a desktop-class Studio.
ReelForge transcribes, ranks and cuts complete thoughts out of long recordings, reframes
them to 9:16, captions them, renders them, inspects the result and repairs bounded defects
— on your machine, without a paid API in the default path.

**Status: `0.9.1-alpha.0` (early-access local-first pre-release).** Core local
generation, opt-in Studio YouTube URL-to-reels import, the web Studio (primary
supported interface) and an experimental Tauri v2 desktop shell are implemented and
locally verified, including a 60.17-minute sustained workload soak (367 jobs, 0
unexpected failures). Stable `v1.0.0` is gated on natural-media editorial validation
with genuine human review and desktop distribution polish (see
[Release readiness](#release-readiness)). This is not an OpusClip replacement and makes
no virality or production-grade editorial quality claims.

## What it does

- Ingests local media (upload or managed local copy) or authorized YouTube URLs (opt-in
  via `yt-dlp` + DNS-pinned application-level `PublicIPProxy` with explicit rights
  confirmation), validates with FFprobe and keeps media immutable per job.
- Transcribes with Faster-Whisper (VAD + word timestamps), CUDA or CPU, with a
  content-addressed ASR cache.
- Ranks candidate windows with explainable lexical, semantic, narrative and multimodal
  signals; an optional local LLM can reorder only valid candidate IDs.
- Reframes to 1080×1920 with seven adaptive layouts, face detection and smoothed tracks.
- Builds a validated Creative Timeline: eight caption presets, B-roll, motion graphics,
  music ducking, SFX and transitions.
- Renders with NVDEC/NVENC when available and libx264 otherwise.
- Runs a six-category QA pass, bounded deterministic self-repair, and writes export
  bundles. Every bundle records `auto_published: false`.
- Ships a loopback-only FastAPI backend and a React 19 Studio with eight screens, a
  timeline editor with revision history, re-rendering and quality-gated export.

## Who it is for

Creators, editors and researchers who want a private, inspectable first pass over long
recordings and a real editing surface to correct it — not a black-box SaaS.

## Screenshots

| Dashboard | Import & Generate |
|---|---|
| ![Dashboard](evidence/phase9/screenshots/01_dashboard.png) | ![Import](evidence/phase9/screenshots/02_import.png) |

| Jobs (live SSE) | Workspace & timeline |
|---|---|
| ![Jobs](evidence/phase9/screenshots/03_jobs.png) | ![Workspace](evidence/phase9/screenshots/04_workspace.png) |

| Quality inspector | Hardware & models |
|---|---|
| ![QA](evidence/phase9/screenshots/05_workspace_qa.png) | ![Hardware](evidence/phase9/screenshots/06_hardware.png) |

These are real Chromium screenshots of the running Studio from the Phase 9 browser
verification (`evidence/phase9/e2e_report.json`), not mockups.

## Architecture

Local-first Python 3.12 pipeline with a versioned IR, persistent stage state and an
optional desktop shell:

```
source → validate/copy → probe → ASR/VAD → transcript validation
       → candidate selection (lexical/semantic/narrative/multimodal)
       → optional LLM reorder (validated IDs only) → DirectorPlan
       → Creative Timeline → captions/framing → FFmpeg render → QA → bounded repair
       → export bundle (auto_published: false)

Studio:  React 19 + TypeScript + Tailwind v4  →  FastAPI /api/v1 (loopback, session token)
Desktop: optional Tauri v2 shell (spawns backend on a free loopback port)
```

See [docs/architecture.md](docs/architecture.md) and [docs/adr/](docs/adr/).

## Hardware acceleration

| Path | Support |
|---|---|
| ASR | CUDA (int8_float16 default on GPU, fp32 selectable) or CPU int8 |
| Encoding | `h264_nvenc` when the FFmpeg build and driver support it, else `libx264` |
| Decoding | NVDEC where available; software fallback |
| Everything else | CPU, with no-GPU fallbacks |

Measured on the development machine (GTX 1650 Ti, 4 GiB): CUDA cold start 4.855 s vs
12.309 s CPU; `int8_float16` 3.519 s vs 6.007 s with −30 % peak RSS; NVENC 8.482 s → 3.024 s
with the fast blur path. These are development-machine numbers, not guarantees.
Hardware presence is probed, never assumed.

## Installation

System prerequisites (installed by you, never by ReelForge): Linux, Python 3.12+,
FFmpeg/FFprobe with libx264, AAC, libass, fontconfig, DejaVu Sans. CUDA/NVENC optional.

From the repository:

```sh
uv sync --extra dev --extra studio --locked   # add --extra cuda for CUDA wheels
.venv/bin/reelforge doctor
```

From a built wheel (Studio assets are included):

```sh
uv build
uv venv /tmp/reelforge-env
uv pip install --python /tmp/reelforge-env/bin/python 'dist/reelforge-0.9.1a0-py3-none-any.whl[studio]'
/tmp/reelforge-env/bin/reelforge doctor
```

ASR models are **not** downloaded automatically. See [Model setup](#model-setup).

## Quick start (CLI)

```sh
reelforge generate input.mp4 --model models/small.en --count 2
reelforge analyze  input.mp4 --model models/small.en
reelforge jobs
reelforge inspect JOB_ID
reelforge cancel JOB_ID
reelforge studio --port 8765        # prints the loopback URL + ephemeral session token
```

Global options such as `--root` precede the command:
`reelforge --root .reelforge generate input.mp4 ...`.
Run `reelforge --help` or see [docs/cli-reference.md](docs/cli-reference.md).

## Studio

```sh
.venv/bin/reelforge studio --port 8765   # serves the built SPA and opens a browser
cd studio && npm run dev                # frontend dev server against the loopback API
```

The API binds to loopback only, requires a per-session bearer token, validates `Host`
and `Origin`, and serves only allowlisted artifacts. The token is injected into the SPA
HTML; it is not placed in URLs by the application. See [SECURITY.md](SECURITY.md).

Eight screens: Dashboard, Import & Generate, Jobs, Workspace (preview, multitrack
timeline, undo/redo, caption studio, creative inspector, QA, feedback), Assets, Hardware
& Models, Export Center, Settings & Cache.

## Supported AI providers

| Provider | State |
|---|---|
| Deterministic baseline (no LLM) | Supported, default |
| Local Ollama / OpenAI-compatible loopback API | Supported (e.g. `qwen2.5:3b`); remote needs explicit opt-in |
| Codex / AGY / OpenCode runtime adapters | **Disabled** (`authorized=False`) pending terms and isolation verification |

The LLM may only reorder validated clip IDs. It cannot emit FFmpeg expressions, paths,
shell commands or executable code.

## Model setup

```sh
.venv/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("Systran/faster-whisper-small.en", local_dir="models/small.en", token=False)'
reelforge models status
reelforge models verify models/small.en
```

Optional weights (YuNet face detection, BGE/E5/MiniLM embeddings, true active-speaker
detection) are registered with pinned sources, sizes and licenses in
`reelforge models list`, but are not bundled. Nothing gated or large is downloaded
silently. See [docs/models.md](docs/models.md).

## Privacy

Everything runs locally by default. No telemetry. No automatic deletion. Job
directories contain private media and transcripts: keep the root private
(`umask 077` is applied). Remote ingestion and remote API endpoints are opt-in and
disabled by default. See [docs/privacy.md](docs/privacy.md).

## Performance

Measured on the development laptop (GTX 1650 Ti, Ryzen 7 4800H, 16 GB). Treat as
indicative:

| Workload | Measured |
|---|---|
| ASR, 38 s fixture | CUDA 4.855 s cold / CPU 12.309 s |
| ASR precision | `int8_float16` 3.519 s, −30 % peak RSS vs fp32 |
| Render, isolated | NVENC 1.342 s vs software; 1.928 s with ASS |
| 60-minute WAV processing | 0.92 MB constant windowed vs 219.72 MB full load |
| Hierarchical 60-minute ranking | 0.1669 s |
| Studio production build | `index.js` 338.85 kB, `index.css` 25.92 kB |
| 60-minute sustained soak | 3,610 s (60.17 min), 367 jobs, 0 unexpected, PSS +0.9% |
| Long-form end-to-end (5/15/30/60 min) | 58 / 117 / 166 / 308 s (synthetic, NVENC) |

Benchmarks are hardware-specific and predominantly synthetic. Details and methodology:
[docs/benchmarks.md](docs/benchmarks.md).

## Known limitations

- **Natural-media editorial quality has not been independently validated.** No
  rights-cleared human-recorded corpus or genuine human review labels are available yet
  ([docs/natural-media-review.md](docs/natural-media-review.md)).
- **Desktop support remains experimental.** The Tauri v2 shell builds and idles at
  0.46% CPU across 4 processes, but window-state persistence, single-instance behavior
  and AppImage/Arch packages are not implemented. Web Studio is the primary supported
  interface.
- **AAC playback in desktop WebKitGTK** may require additional system GStreamer
  packages (`gst-libav` for `avdec_aac`; ReelForge does not install system packages).
- **YouTube URL import uses application-level egress controls** (`PublicIPProxy` +
  isolated `yt-dlp` flags + explicit permission checkbox). It is **not** enforceable
  OS-kernel network-namespace isolation; do not expose it to untrusted users. See
  [SECURITY.md](SECURITY.md).
- **True active-speaker detection is unavailable** (current ASD is a lip-motion/audio
  proxy). Optional neural models (YuNet, ONNX embeddings, ASD) require separate setup
  and further verification.
- **Codex, AGY and OpenCode runtime adapters remain disabled** (`authorized=False`)
  pending usage-terms and tool-free isolation verification.
- **Pillow residual security risk**: `CVE-2026-137940` (CWE-190 in `PIL.ImageMath`,
  no fixed PyPI release above `13.0.0` yet). ReelForge does not import `PIL.ImageMath`
  and enforces `PIL.ImageFont`-only imports via an AST test; see [AUDIT.md](AUDIT.md).
- **Benchmarks are hardware-specific and predominantly synthetic.**

## Release readiness

See [RELEASE.md](RELEASE.md) for the acceptance matrix and [AUDIT.md](AUDIT.md) for the
independent audit. Version: **`0.9.1-alpha.0`** (`0.9.1a0` PEP 440); release verdict:
**NO-GO for stable `v1.0.0`**, **GO for a labelled public alpha pre-release**.

## Roadmap

See [ROADMAP.md](ROADMAP.md). Next: natural-media evaluation corpus, human review
calibration, desktop distribution polish, optional model verification, and verified
YouTube ingestion behind OS isolation.

## Contributing

Development contract: [AGENTS.md](AGENTS.md). Contribution guide:
[CONTRIBUTING.md](CONTRIBUTING.md). Verify before claiming:

```sh
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
.venv/bin/mypy src
.venv/bin/pytest -q
(cd studio && npm run build)
```

## License

MIT. Third-party components and model licenses: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
and [docs/licenses.md](docs/licenses.md).
