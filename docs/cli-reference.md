# CLI reference

`reelforge [--root PATH] COMMAND ...` — the global `--root` precedes the command and
defaults to `.reelforge`.

## Core

| Command | Purpose |
|---|---|
| `doctor` | Tool, hardware and FFmpeg capability summary |
| `hardware [--no-smoke]` | Hardware discovery; smoke probes encoders |
| `analyze INPUT --model DIR` | Transcribe, rank and write a timeline without rendering |
| `generate INPUT --model DIR [options]` | Full pipeline: analysis, creative edit, render, QA, repair, export |
| `benchmark INPUT [--encoder ...]` | Measured generation run with metrics |
| `jobs` | List persistent jobs |
| `inspect JOB_ID` | Show job state and stage artifacts |
| `cancel JOB_ID` | Request cancellation (process group is killed) |
| `recover JOB_ID` / `restart JOB_ID` | Recover a crashed worker / restart as a new immutable job |

Common `generate` options: `--minimum`, `--maximum`, `--count`, `--topic`, `--framing`,
`--device {auto,cpu,cuda}`, `--encoder {auto,libx264,h264_nvenc}`, `--caption-preset`,
`--profile`, `--intensity`, `--reduced-motion`, `--hook-title`, `--ranking-mode
{semantic,lexical}`, `--transcript FILE`, `--provider-url`, `--provider-model`,
`--quality {fast,balanced,maximum}`, `--fallback-policy {deterministic,strict}`,
`--allow-remote` (disabled by default).

## Studio

| Command | Purpose |
|---|---|
| `studio [--host 127.0.0.1] [--port 8765] [--no-open] [--static-dir PATH]` | Start the loopback API + SPA |

The command prints JSON containing the URL, the ephemeral session token and the static
directory. Keep that token private.

## Providers and configuration

| Command | Purpose |
|---|---|
| `providers [--url URL] [--model M]` | Status of baseline/Ollama/compatible/gated adapters |
| `providers models NAME [--url URL]` | List models exposed by a provider |
| `providers test NAME [--url] [--model] [--api-key-env] [--allow-remote-api]` | Probe one provider |
| `config show` / `config set ...` | Inspect or update user configuration |

API keys are read from environment variables named in configuration; they are never
stored in SQLite, logs or the Studio UI.

## Models and assets

| Command | Purpose |
|---|---|
| `models list` | Registry: pinned repo, size, license, required files |
| `models status [--models-root PATH]` | Which weights are installed |
| `models verify PATH` | Integrity check |
| `models remove PATH` | Remove a local model |
| `assets ...` | Manage B-roll/music/SFX assets |
| `search QUERY ...` | Semantic/lexical transcript search |
| `feedback ...` | Inspect or export editorial feedback |
| `cache status` / `cache prune [--max-mb] [--max-age-days] [--dry-run]` | Cache inspection and safe eviction |

## Exit behavior

Jobs run in the foreground. Ctrl-C kills the active process group. Failures report a
stage and a safe error category, never private command lines or credentials.
