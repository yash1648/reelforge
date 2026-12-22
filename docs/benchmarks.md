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

## Phase 10 additions (2026-12-22)

### ASR precision comparison (`scripts/evaluate_asr_precision.py`)

Same 38.4 s synthetic fixture, Faster-Whisper `small.en`, CUDA, one run per
compute type. **No human reference transcript exists**, so the comparison below
measures self-consistency against float32, not recognition accuracy (a genuine
WER is unavailable).

| Compute type | Wall (s) | Peak RSS (MiB) |
|---|---:|---:|
| `float32` | 9.487 | 1488.0 |
| `float16` | 7.274 | 953.7 |
| `int8_float16` | 4.980 | 1085.4 |

Word/character edit distance versus float32 was **0 / 0** for both reduced
precisions on this fixture (104 words). That is consistent with, not proof of,
lossless quantization: one synthetic clip cannot establish general accuracy.
Raw output: `evidence/phase10/asr_precision_summary.json`.

A real defect found during this run: the default CUDA path probed
`int8_float16` as supported but model loading could still reject it; the old
fallback jumped straight to CPU. It now retries safer CUDA types
(`float16`, `float32`) before CPU and records each failed attempt as a warning.

### Packaging

| Artifact | Before | After |
|---|---:|---:|
| sdist | 450 MB (included `studio/node_modules`, evidence corpus, model files) | 260 KB |
| wheel | 120 KB, **no Studio SPA** | 221 KB, includes `reelforge/studio_dist` |

### Desktop shell

Tauri v2 debug binary built with Rust 1.100.1 against WebKitGTK 4.1. It selects a
free loopback port, starts the backend, renders the Studio SPA, and removes the
backend on exit and after `SIGKILL` (`PR_SET_PDEATHSIG`). H.264 video playback was
verified under WebKitGTK (`readyState=4`, 1080×1920, advancing clock); AAC audio
needs system GStreamer plugins that are not installed.

### Sustained workload soak (`scripts/soak_phase10.py`)

Measured **606.8 s (10.1 min)** of back-to-back real generation jobs on CPU +
libx264: **46 completed, 0 failed, 1 cancelled deliberately**, 1167 resource
samples. Peak process-tree RSS **693.9 MiB**, peak file descriptors **16**, peak
process tree size **2**, working directory **1210 MiB** (no pruning during the
run). This is a partial sustained test: the requested **60-minute** soak was not
executed, so endurance at one hour remains unproven. A provider failure during a
separate job with `http://127.0.0.1:9/v1` fell back to the deterministic baseline
and completed successfully.

### Long-form end-to-end scalability

Full pipeline (ASR → ranking → creative edit → NVENC render → QA) on concatenated
fixture speech, `--count` 2–3, CUDA ASR, `h264_nvenc`:

| Input | Actual duration | Pipeline wall | ASR wall | ASR peak RSS | Render wall (clips) | Render peak RSS | Reels |
|---|---:|---:|---:|---:|---:|---:|---:|
| 5 min | 307 s | 58.4 s | 14.2 s | 1280 MiB | 6.1 / 7.5 / 7.6 s | 647 MiB | 3 |
| 15 min | 883 s | 117.1 s | 62.1 s | 1802 MiB | 6.0 / 9.2 s | 633 MiB | 2 |
| 30 min | 1766 s | 165.6 s | 89.3 s | 2536 MiB | 5.2 / 5.5 s | 630 MiB | 2 |
| 60 min | 3571 s | 307.5 s | 171.7 s | 4200 MiB | 3.0 / 5.7 / 5.8 s | 648 MiB | 2 |

All runs exited 0 and produced verified or verified-with-warnings reels. ASR
memory grows with input length (4.2 GiB at 60 min against the 6 GiB process
limit), so longer or multilingual models need headroom. The 5-min run differs in
clip count, so it is not a strict apples-to-apples timing comparison. Raw:
`evidence/phase10/longform_summary.json`.

One environment finding: the 60-minute run initially failed at ingest with
"Insufficient free storage" because the job root was on a 7.6 GiB `/tmp` tmpfs.
Re-running with the root on the main filesystem (261 GiB free) succeeded. Disk
space is checked before ingestion, which is correct behavior.
