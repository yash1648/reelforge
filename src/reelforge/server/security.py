"""Security primitives for the loopback-only ReelForge Studio backend."""

from __future__ import annotations

import hmac
import secrets
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException, Request, status

ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]", "testserver"})
ALLOWED_ARTIFACTS = frozenset(
    {
        "captions.srt",
        "captions.ass",
        "creative.json",
        "quality_report.json",
        "bundle.json",
        "vision.json",
        "multimodal.json",
        "timeline_revisions.json",
    }
)


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def is_allowed_host(host_header: str | None) -> bool:
    """Reject DNS-rebinding Host headers not targeting loopback."""
    if not host_header:
        return False
    # Strip optional port while preserving bracketed IPv6 literal
    raw = host_header.strip().lower()
    if raw.startswith("["):
        end = raw.find("]")
        hostname = raw[: end + 1] if end != -1 else raw
    else:
        hostname = raw.split(":", 1)[0]
    return hostname in ALLOWED_HOSTS


def is_allowed_origin(origin_header: str | None) -> bool:
    """Reject cross-origin browser requests except loopback dev/studio origins."""
    if not origin_header:
        return True
    parsed = urlparse(origin_header)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def extract_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    hdr = request.headers.get("x-reelforge-token", "")
    if hdr:
        return hdr.strip()
    # Allow query token strictly on read-only streaming/SSE endpoints (EventSource / <video>).
    if request.method == "GET" and (
        request.url.path.endswith(("/video", "/stream", "/events", "/file"))
        or "/artifact/" in request.url.path
    ):
        return request.query_params.get("token", "").strip()
    return ""


def verify_session(request: Request, expected_token: str) -> None:
    if not is_allowed_host(request.headers.get("host")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Disallowed Host header")
    if not is_allowed_origin(request.headers.get("origin")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Cross-origin request blocked"
        )
    provided = extract_token(request)
    if not provided or not hmac.compare_digest(provided, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing session token"
        )


def safe_child(base: Path, name: str) -> Path:
    """Ensure a resolved path stays strictly inside base without symlinks."""
    if not name or "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsafe filename")
    root = base.resolve()
    candidate = root / name
    if candidate.is_symlink():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Symlink rejected")
    try:
        resolved = candidate.resolve()
        resolved.relative_to(root)
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Path traversal blocked"
        ) from exc
    return candidate
