# ReelForge

Local-first, inspectable long-video → vertical-clip CLI. This is an early functional local-file MVP, not an OpusClip-quality replacement. No paid API, no web UI, no runtime agent shell access.

Implemented: persistent source copies, FFprobe validation, Faster-Whisper with VAD and word timestamps, content-addressed ASR cache, explainable sentence-based ranking, frame-aligned JSON timelines, 9:16 fit/blur or static center crop, measured caption layout with karaoke emphasis, SRT/ASS, NVENC probing and libx264 fallback, AAC audio, output validation, SQLite jobs/cancellation/recovery, optional localhost compatible-API ranking.

URL ingestion is deliberately disabled pending a hardened downloader. Face tracking, scene analysis and semantic embeddings are not implemented. Review clips before publication: heuristic completeness cannot guarantee context preservation.

## Setup

Requires Linux, Python 3.12+, FFmpeg/FFprobe with libx264, AAC, libass, fontconfig and DejaVu Sans. Install those separately with your system administrator; setup never changes the system. Existing CUDA/NVENC is optional.

```sh
uv sync --extra dev --locked
.venv/bin/reelforge doctor
```

One-time, explicitly initiated model download (roughly 0.5 GB for small.en; license MIT). Runtime uses local model files only. The model card and actual file hashes should be retained when distributing an application.

```sh
.venv/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("Systran/faster-whisper-small.en", local_dir="models/small.en", token=False)'
.venv/bin/reelforge analyze /absolute/path/video.mp4 --model models/small.en
.venv/bin/reelforge generate /absolute/path/video.mp4 --model models/small.en --count 3
```

Use multilingual `small` instead of `small.en` for other languages, subject to font coverage. Choose larger models explicitly when accuracy needs justify memory and time. Hardware fallback never silently downsizes the model. GPU FP32 and CPU INT8 use the same model; quantization may affect accuracy and requires a real-media evaluation.

## Commands

```sh
reelforge --root .reelforge generate input.mp4 --minimum 15 --maximum 45 --count 2 --framing fit
reelforge generate input.mp4 --device cpu --encoder libx264 --topic 'camera technique'
reelforge jobs
reelforge inspect JOB_ID
reelforge cancel JOB_ID
reelforge recover JOB_ID
reelforge restart JOB_ID
reelforge providers
reelforge providers --url http://127.0.0.1:11434/v1 --model MODEL
reelforge generate input.mp4 --provider-url http://127.0.0.1:11434/v1 --provider-model MODEL
reelforge benchmark input.mp4 --encoder libx264 --count 1
```

`benchmark` performs a measured generation run; `metrics.json` records process measurements. Use `scripts/benchmark_paths.py` for sequential encoder comparison on the synthetic fixture. Global `--root` precedes the command. Jobs run in the foreground; another CLI can cancel them. Ctrl-C kills the active process group. After a crash, `recover` verifies no worker holds the job lock and marks it interrupted; `restart` creates a new immutable job, reusing validated ASR cache where possible. Source paths must still exist on restart.

Default limits: 4 GiB input, two hours, 4K input pixel count, 6 GiB sampled process memory, one hour ASR, 30 minutes per render, 2 GiB per generated file, 1–20 clips of 1–180 seconds. Limits are configurable where exposed. Processing is sequential. Per-process limits are safeguards, not a hardened hostile-media sandbox or global disk quota.

To use an externally reviewed transcript, pass `--transcript file.json`. Schema: `{"segments":[{"start":0,"end":1000000,"text":"Hello.","words":[{"start":0,"end":1000000,"text":"Hello."}]}]}`. Times are integer microseconds. Words are optional; absent/bad alignment produces segment captions, never fabricated timings. Empty speech or no complete candidates fails clearly.

## Artifacts and development

Each `.reelforge/JOB_ID/` contains `source.media`, `source.json`, `transcript.json`, `timeline.json`, `outputs.json`, `metrics.json` and `clip-NN/{captions.srt,captions.ass,reel.mp4}` as stages complete. Partial outputs are not published as final reels. These files contain private media/transcripts: keep the root private. There is no automatic deletion or telemetry.

```
src/reelforge/  core, process, media, asr, discovery, captions, render, providers, store, pipeline, cli
tests/         unit, subprocess, local HTTP and FFmpeg integration tests
scripts/       synthetic fixture and measured backend comparison
 docs/         architecture, requirements, licenses, benchmarks and ADRs
evidence/      measured reports and frame evidence; large artifacts ignored
```

See [HANDOFF.md](HANDOFF.md), [architecture](docs/architecture.md), [security](SECURITY.md), [licenses](docs/licenses.md), and [benchmarks](docs/benchmarks.md).
