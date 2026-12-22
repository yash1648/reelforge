# Troubleshooting

## `Missing executable: ffmpeg`
Install FFmpeg/FFprobe with libx264, AAC, libass and fontconfig. Run `reelforge doctor`.

## `No speech detected` / no candidates
The source may be silent, music-only or in a language the chosen model does not know.
Use the multilingual `small` model, check the transcript with `reelforge analyze`, or
pass an externally reviewed `--transcript file.json`.

## ASR model errors
Models are never auto-downloaded. Install them explicitly and pass
`--model /absolute/path/to/model`. `reelforge models status` shows what is present.

## CUDA out of memory
Use `--device cpu`, a smaller model, or fewer concurrent jobs. The scheduler admits work
by VRAM, but the GPU is shared with other applications. CPU int8 is slower but safe.

## `h264_nvenc` unavailable
ReelForge probes the encoder and falls back to libx264. Check `reelforge doctor`; a
driver/FFmpeg mismatch is a system issue, not a ReelForge setting.

## Studio: 401 Invalid session token
The token is ephemeral per server start. Restart `reelforge studio`, use the token printed
in its JSON output (or reopen the SPA served by the backend). Tokens from a previous run
are invalid.

## Studio: 403 Disallowed Host / Cross-origin request blocked
Open the Studio through `127.0.0.1`, `localhost` or `::1`. Reverse proxies and custom
hostnames are intentionally rejected (DNS-rebinding defense).

## Studio page is blank or returns `{"detail":"Not Found"}`
The built SPA is missing. Run `cd studio && npm run build`, or install a wheel that
contains `reelforge/studio_dist`.

## Desktop shell: video plays but there is no sound
WebKitGTK uses GStreamer. On Arch Linux, `gst-libav` provides `avdec_aac` (and
`avdec_h264`); `gst-inspect-1.0 avdec_aac` checks whether it is installed. Hardware
H.264 decoders (`nvh264dec`/`vulkanh264dec`) do not decode AAC audio. ReelForge does
not install system packages.

## `Insufficient workspace storage` (or `/tmp` fills during ingestion)
Set `REELFORGE_WORKSPACE=/disk/path/reelforge` or pass `--root /disk/path/reelforge`
pointing to a disk-backed filesystem with at least source size + 512 MiB free (reflink
filesystems such as Btrfs/XFS avoid duplicating local source bytes). Studio places its
scratch `tempfile.tempdir` inside `<workspace>/tmp`.

## Desktop shell does not start the backend
Set `REELFORGE_BIN` to the `reelforge` executable, or run from a checkout that has
`.venv/bin/reelforge`. The shell searches `REELFORGE_BIN`, `PATH`, then parent directories.

## Captions show missing glyphs
The font lacks a character used in the transcript. Install a font that covers the
language or choose a different caption preset; the render fails rather than drawing
boxes.

## Port already in use
`reelforge studio --port 0` is not supported; pick another port. The desktop shell picks
a free port automatically.

## A job was interrupted
`reelforge recover JOB_ID` marks it interrupted after verifying no worker holds the lock;
`reelforge restart JOB_ID` creates a new immutable job and reuses validated ASR cache.

## YouTube download fails (`JS challenge solver unavailable`, `HTTP 403`, or `unavailable`)
Run `reelforge doctor` and inspect `youtube_runtime`. YouTube extraction requires
`yt-dlp` + `yt-dlp-ejs` (bundled via `yt-dlp[default]`) and an external JavaScript
runtime (**Deno >= 2.3** or **Node.js >= 22** on `PATH`). Private, age-restricted,
bot-checked, geo-blocked, or DRM videos are not bypassed; download or export your
permitted footage locally and use Studio's **Local File** import instead. Expand
**Diagnostic details** on the failed job in Studio for sanitized `yt-dlp` messages.
