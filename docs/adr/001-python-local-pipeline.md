# ADR 001 — Python orchestration, established native engines
Accepted 2026-12-22. Use Python/SQLite/FFmpeg/Faster-Whisper. Avoid Rust and a web UI before measured need. Inference and rendering run in killable workers, with no cloud dependency. Consequence: host codec/driver variation requires runtime probing and preserved evidence.
