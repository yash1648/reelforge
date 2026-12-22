# Dependency and model licensing review

Reviewed official upstream sources on 2026-12-22. This is an engineering inventory, not a redistribution clearance or legal opinion. No binaries/models are bundled in the source repository. `uv.lock` pins the tested Python dependency graph; FFmpeg/drivers/fonts remain host dependencies.

| Component | License / distribution consideration |
|---|---|
| ReelForge source | MIT, LICENSE |
| [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE) | MIT; preserve notices |
| [CTranslate2](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE) | MIT; wheel/native dependency notices also apply |
| [small.en converted weights](https://huggingface.co/Systran/faster-whisper-small.en) | Model card MIT; model revisions and file digests retained with downloaded artifacts |
| [Silero VAD](https://github.com/snakers4/silero-vad/blob/master/LICENSE) | MIT; bundled by Faster-Whisper; preserve attribution |
| [FFmpeg](https://ffmpeg.org/legal.html) | Normally LGPL, optional GPL components change build obligations. Host build enables GPL and version3, including libx264. Do not describe this binary as LGPL-only. Codec patents may impose jurisdiction/use-specific obligations. |
| [libass](https://github.com/libass/libass/blob/master/COPYING) | ISC; font/render dependencies retain own notices |
| httpx / psutil / fontTools / Pillow | BSD-3-Clause / BSD-3-Clause / MIT / HPND respectively; transitive dependencies require notice inventory before binary release |
| OpenCV (`opencv-python-headless`) | Apache-2.0; wheel bundles FFmpeg/other third-party binaries with their own notices; review before redistribution |
| ONNX Runtime (optional `[embed]` extra) | MIT; optional native providers may carry additional terms |
| FastAPI / uvicorn / pydantic (Studio extra) | MIT / BSD-3-Clause / MIT |
| React 19, Vite, Tailwind v4, TanStack Query, Zustand, lucide-react | MIT / MIT / MIT / MIT / MIT / ISC (frontend, not bundled in Python wheel except the compiled SPA) |
| Tauri v2 | MIT or Apache-2.0 (desktop shell only) |
| DejaVu Sans | Font license includes Bitstream Vera terms and public-domain DejaVu changes; use host font, do not strip notices if bundled |
| PySceneDetect (evaluated, absent) | BSD-3-Clause; no current runtime dependency |
| WhisperX (evaluated, absent) | BSD-2-Clause currently; separate forced-aligner/diarization model terms must be checked |
| yt-dlp (evaluated, absent) | Source Unlicense; some distributed executables include other licensed code. Source license grants no platform/media download rights. |
| CUDA/NVENC/driver | NVIDIA proprietary host components; not redistributed, no installation performed |

Synthetic fixture: original script in `evidence/fixture.txt`, FFmpeg test pattern, locally synthesized speech using Piper LJ Speech high. [Voice model card](https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/ljspeech/high/MODEL_CARD) identifies public-domain training data; repository weights are MIT-labelled. Piper is an existing local test tool, not a ReelForge dependency. Initial exploratory Lessac-generated fixture was replaced after finding restrictive linked dataset terms; it is not the published benchmark fixture. Large voice/model/media artifacts are ignored by git. Review exact package/model notices again before any redistribution.
