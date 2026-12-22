# Model management

ReelForge never downloads models silently. The registry (`reelforge models list`)
records, for each model, the pinned source repository, approximate size, license and
required files.

## States

Each model is reported in one of four distinct states:

1. **Interface available** — code can use it.
2. **Weights installed** — files present and integrity-verified.
3. **Inference verified** — a real inference has run locally.
4. **Quality validated** — measured against a labelled evaluation set.

Do not collapse these: a registered model with no weights is not "supported".

## Required for core work

| Model | Purpose | Notes |
|---|---|---|
| Faster-Whisper (`small.en`, `small`, …) | ASR | MIT; download explicitly (see README) |

```sh
reelforge models status --models-root models
reelforge models verify models/small.en
```

## Optional

| Model | Purpose | Status in 0.9.0-alpha |
|---|---|---|
| YuNet ONNX | Neural face detection | Not installed; Haar detector is the fallback |
| BGE-small / E5-small / MiniLM | Semantic embeddings | Not installed; TF-IDF/LSA fallback |
| True ASD weights | Active-speaker detection | Not installed; lip-motion + audio-energy proxy only |
| Silero VAD | Speech activity | Bundled through Faster-Whisper |

`reelforge models list` is authoritative for the current registry.

## Storage and safety

Keep weights outside the repository (`models/` is git-ignored). Downloads are explicit,
pinned and checked; gated or large models are never fetched automatically. Model files
are runtime data, never redistributed with ReelForge.
