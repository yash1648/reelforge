# Third-party notices

ReelForge is MIT-licensed. It depends on the following components but does not bundle
them in the wheel or sdist. Versions come from `uv.lock` / `studio/package-lock.json`.

## Python runtime

| Component | License | Role |
|---|---|---|
| faster-whisper / CTranslate2 | MIT | ASR inference |
| httpx | BSD-3-Clause | Local/remote HTTP provider client |
| psutil | BSD-3-Clause | Process resource sampling |
| Pillow | MIT-CMU (HPND) | Caption layout, icon generation |
| fonttools | MIT | Font coverage checks |
| numpy | BSD-3-Clause | Numeric arrays |
| opencv-python-headless | Apache-2.0 (OpenCV) | Face detection, image ops |
| fastapi / uvicorn / pydantic / python-multipart (Studio extra) | MIT / BSD-3 / MIT / Apache-2.0 | Local API server |
| nvidia-cublas-cu12 / nvidia-cudnn-cu12 (CUDA extra) | NVIDIA proprietary redistribution terms | CUDA runtime |

## Frontend

React, React DOM, TanStack Query, Zustand, lucide-react (ISC), Vite, TypeScript,
Tailwind CSS, @vitejs/plugin-react, @tailwindcss/vite. See the lockfile for versions and
each package's license.

## Desktop

Tauri v2 (MIT/Apache-2.0), WebKitGTK, GTK 3, and the Rust crates in
`studio/src-tauri/Cargo.lock`.

## External programs (not distributed)

FFmpeg/FFprobe with libx264, libass, AAC, NVENC support (your system build; check its
license flags), fontconfig, DejaVu Sans (Bitstream Vera / public-domain additions),
Ollama (optional local LLM runtime), yt-dlp (only for explicit opt-in remote ingestion).

## Model weights (never redistributed)

Faster-Whisper models (e.g. `Systran/faster-whisper-small.en`, MIT), optional
BGE/E5/MiniLM embedding models, YuNet (MIT), Silero VAD (MIT). Download them yourself
from their pinned sources and keep their licenses with your installation. See
`docs/licenses.md` and `docs/models.md`.
