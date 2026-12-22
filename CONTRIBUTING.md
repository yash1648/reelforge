# Contributing

ReelForge is local-first and inspectable. Contributions must preserve that.

## Ground rules

- Read `AGENTS.md` (canonical contract), `HANDOFF.md` and `PROGRESS.md` first.
- Do not add cloud inference to the default path. Keep no-LLM and CPU fallbacks.
- Use argv subprocesses only; never a shell. Treat media, metadata, captions,
  transcripts and provider output as untrusted data.
- Never invent timestamps, metrics, benchmark numbers or virality claims.
- Keep changes repository-local; do not publish or push without the owner's approval.

## Development

```sh
uv sync --extra dev --extra studio --locked
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
.venv/bin/mypy src
.venv/bin/pytest -q
(cd studio && npm run build)
```

Hardware/ASR tests need explicit local fixtures and must not download models
implicitly.

## Pull requests

1. Add a meaningful test for every behavior change.
2. Update `HANDOFF.md`, `PROGRESS.md`, `ROADMAP.md` or the ADRs when the change is
   material.
3. State measured, estimated and unavailable results separately.
4. Keep the diff focused; avoid speculative abstractions and new dependencies.
5. Run the full verification block above and paste the real output.

## Reporting security issues

See `SECURITY.md`. Do not open a public issue containing an exploit or secret.
