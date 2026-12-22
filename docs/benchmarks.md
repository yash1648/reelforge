# Benchmarks and acceptance evidence — 2026-12-22 (Phase 1.1)

## Method
Repeated-run benchmarks (3 runs per configuration: 1 cold ASR + 2 warm cached ASR) on `evidence/fixture.mp4` (38.4s, 1280×720, 30fps, synthetic LJ Speech Piper voice), using `--framing smart --caption-preset bold_kinetic --ranking-mode semantic`. Raw results in `evidence/corpus/evaluation_report.json`.

| Path | Cold ASR (s) | ASR Peak RSS | Vision (s) | Median Render (s) | Render Peak RSS | Median Warm Wall (s) |
|---|---:|---:|---:|---:|---:|---:|
| `cpu` + `h264_nvenc` | 12.309s | 905.8 MiB | 1.82–1.84s | 12.663s | 574.8 MiB | 15.730s |
| `cuda` + `h264_nvenc` | 4.855s | 1508.0 MiB | 1.84–1.90s | 12.615s | 575.9 MiB | 15.514s |
| `cuda` + `libx264` | 4.914s | 1493.6 MiB | 1.81–1.88s | 14.904s | 580.2 MiB | 17.862s |

### Key findings
- **Project-local CUDA 12 ASR**: Installing `nvidia-cublas-cu12==12.9.3.13` and `nvidia-cudnn-cu12==9.29.0.40` in `.venv` (`[cuda]` extra) + `RTLD_GLOBAL` preloading in `asr.py` reduces cold `small.en` transcription from `12.309s` (CPU INT8) to `4.855s` (CUDA FP32), a **2.54x speedup** without modifying system drivers or global CUDA 13.5.
- **NVENC vs libx264 bottleneck**: `h264_nvenc` (`12.615s`) is ~15% faster than `libx264` (`14.904s`) because the CPU FFmpeg filtergraph (`boxblur=30:3`, `scale`, `overlay`, and `libass` subtitle rasterization) dominates frame-processing time rather than H.264 entropy encoding.
- **Vision overhead**: 4fps OpenCV Haar face detection + HSV/luma scene-cut analysis adds `1.81–1.90s` per ~11.5s clip.

## Corpus evaluation (`evidence/corpus/`)
Five categories evaluated end-to-end with `--ranking-mode semantic`, all producing valid 1080×1920 H.264/AAC MP4s with A/V start offset <= 0.067s:
- `01_talking_head` (`smart`, `bold_kinetic`): `dynamic_crop` centered on face (`x=436`), 0 no-face samples, 11.872s wall.
- `02_two_person` (`smart`, `podcast_highlight`): detected 2 wide faces (`multi_face_wide_samples=47/48`), automatically fell back to `fit` so both speakers remained visible, 14.259s wall.
- `03_educational_slides` (`smart`, `clean_minimal`): detected 0 faces (`84/84`), automatically fell back to `fit` preserving full slide text, 12.679s wall.
- `04_multi_scene_moving` (`face`, `bold_kinetic`): tracked moving face across 28 keyframes (`x=276..726`), detected hard scene cut at `6.2s` and reset camera, 9.640s wall.
- `05_noisy_background` (`smart`, `podcast_highlight`): handled pink-noise speech + unaligned long-segment pagination cleanly, 7.560s wall.

All 5 contact sheets (`evidence/corpus/*_sheet.png`) were visually inspected. Subjective human evaluation on natural non-synthetic footage remains pending.
