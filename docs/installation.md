# Installation

ReelForge is a local Python 3.12+ application. Nothing here is published to a package
index; install from a wheel you build yourself.

## System prerequisites

Install these yourself (ReelForge never changes system packages):

- Linux (developed on Arch/Omarchy; macOS/Windows untested)
- FFmpeg + FFprobe with libx264, AAC, libass, fontconfig
- DejaVu Sans (or another caption font that covers your language)
- Optional: NVIDIA driver + CUDA for GPU ASR, NVENC/NVDEC for hardware video
- Optional desktop audio: GStreamer AAC decoder (`gst-libav` for `avdec_aac`, plus
  `gst-plugins-good/bad/ugly` as needed; verify with `gst-inspect-1.0 avdec_aac`)

## From the repository (recommended for development)

```sh
uv sync --extra dev --extra studio --locked   # add --extra cuda for CUDA wheels
.venv/bin/reelforge doctor
.venv/bin/reelforge studio --port 8765
```

## From a wheel

```sh
uv build
uv venv /tmp/reelforge-env
uv pip install --python /tmp/reelforge-env/bin/python 'dist/reelforge-0.9.0a0-py3-none-any.whl[studio]'
/tmp/reelforge-env/bin/reelforge doctor
/tmp/reelforge-env/bin/reelforge studio --port 8765
```

The wheel contains the built Studio SPA. The sdist contains source plus the SPA; building
a wheel from it needs no Node toolchain.

## Verify the install

```sh
reelforge doctor
reelforge hardware --no-smoke
reelforge models list
reelforge cache status
```

## Upgrade / uninstall

```sh
uv pip install --python /tmp/reelforge-env/bin/python --upgrade 'dist/reelforge-0.9.0a0-py3-none-any.whl[studio]'
rm -rf /tmp/reelforge-env          # uninstall the app
rm -rf .reelforge                 # delete local jobs, caches and Studio data
```

Remove `.reelforge` only when you no longer need its media or transcripts.
