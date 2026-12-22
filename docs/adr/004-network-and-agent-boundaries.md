# ADR 004 — Fail closed for remote ingestion and runtime agents
Accepted 2026-12-22. Direct YouTube ingestion is deferred until DNS-pinned public-IP egress and redirect controls can cover every extractor/CDN request. No generic URL downloader. This is a visible Phase 1 gap, not implemented functionality.

Compatible API supports explicitly selected loopback IP endpoints and only ranking existing IDs. Codex/AGY/OpenCode remain disabled: coding-agent authentication and technical programmability do not automatically grant third-party media inference rights or safe tool-free execution. No credentials read or extracted. Consequence: functional no-LLM baseline remains essential; actual Ollama inference still needs a loaded local model.
