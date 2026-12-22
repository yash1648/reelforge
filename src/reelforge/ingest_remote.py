"""Hardened YouTube ingestion with DNS-pinned public-IP egress proxy and yt-dlp isolation."""

import asyncio
import hashlib
import importlib.metadata
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .core import US, Cancelled, ForgeError
from .media import probe
from .process import run
from .storage import require_space


class RemoteIngestError(ForgeError):
    """Classified remote ingestion error carrying sanitized diagnostic lines."""

    def __init__(self, message: str, diagnostic: str = "") -> None:
        super().__init__(message)
        self.diagnostic = diagnostic


def find_ytdlp() -> str | None:
    """Prefer the project venv yt-dlp executable, falling back to PATH."""
    venv_bin = Path(sys.executable).parent / "yt-dlp"
    if venv_bin.is_file() and os.access(venv_bin, os.X_OK):
        return str(venv_bin)
    return shutil.which("yt-dlp")


def _parse_major_version(text: str) -> int | None:
    match = re.search(r"(\d+)", text)
    return int(match.group(1)) if match else None


def detect_js_runtime() -> dict[str, object]:
    """Detect a supported external JavaScript runtime (Deno >=2.3 or Node.js >=22)."""
    for candidate in ("deno", "node"):
        path = shutil.which(candidate)
        if not path:
            continue
        try:
            proc = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5)
            ver = (proc.stdout or proc.stderr).strip().splitlines()[0].strip()
        except (OSError, subprocess.SubprocessError, IndexError):
            ver = ""
        major = _parse_major_version(ver)
        supported = (candidate == "deno" and (major is None or major >= 2)) or (
            candidate == "node" and major is not None and major >= 22
        )
        if supported:
            return {"name": candidate, "path": path, "version": ver, "supported": True}
    return {"name": None, "path": None, "version": None, "supported": False}


def check_youtube_runtime() -> dict[str, object]:
    """Return project yt-dlp, yt-dlp-ejs, and JS runtime readiness for diagnostics."""
    ytdlp_path = find_ytdlp()
    ytdlp_ver: str | None = None
    if ytdlp_path:
        try:
            ytdlp_ver = run([ytdlp_path, "--version"], timeout=5).strip()
        except ForgeError:
            ytdlp_ver = None
    ejs_spec = importlib.util.find_spec("yt_dlp_ejs")
    ejs_ver: str | None = None
    if ejs_spec is not None:
        try:
            ejs_ver = importlib.metadata.version("yt-dlp-ejs")
        except importlib.metadata.PackageNotFoundError:
            ejs_ver = "installed"
    js = detect_js_runtime()
    return {
        "ytdlp_path": ytdlp_path,
        "ytdlp_version": ytdlp_ver,
        "yt_dlp_ejs": ejs_ver,
        "js_runtime": js,
    }


def sanitize_diagnostic(raw: str, *, limit: int = 800) -> str:
    """Strip URLs, tokens, cookies, and local paths from yt-dlp diagnostic output."""
    kept: list[str] = []
    for line in raw.splitlines():
        s = re.sub(r"[\x00-\x1f\x7f]", " ", line).strip()
        if not s or s.startswith("download:"):
            continue
        if re.match(r"^\d+\.\d+%\s", s):
            continue
        s = re.sub(r"https?://\S+", "[url]", s)
        s = re.sub(r"/(?:tmp|home|var)/[^\s'\"]+", "[path]", s)
        s = re.sub(r"(?i)(token|cookie|sig|key|signature)=[^\s&'\"]+", r"\1=[redacted]", s)
        if s not in kept:
            kept.append(s[:220])
        if sum(len(x) + 1 for x in kept) >= limit:
            break
    return "\n".join(kept)[:limit]


def classify_ytdlp_error(raw: str, exit_code: int, *, blocked: bool = False) -> tuple[str, str]:
    """Map yt-dlp output to a concise user-facing error and sanitized diagnostics."""
    diag = sanitize_diagnostic(raw)
    low = raw.lower()
    if blocked:
        return ("Proxy rejected remote request: non-public or non-HTTPS egress blocked", diag)
    if (
        "no supported javascript runtime" in low
        or "yt-dlp-ejs" in low
        or "challenge solving failed" in low
    ):
        return (
            "YouTube JS challenge solver unavailable (requires Deno >=2.3 or Node.js >=22 and yt-dlp-ejs)",
            diag,
        )
    if "file is larger than max-filesize" in low:
        return ("Downloaded media exceeds maximum size limit", diag)
    if "no space left on device" in low or "enospc" in low:
        return ("Insufficient workspace storage during download", diag)
    if (
        "sign in to confirm" in low
        or "age-restricted" in low
        or "members-only" in low
        or "drm" in low
    ):
        return ("Video requires authentication, age verification, or is access-restricted", diag)
    if "not available in your country" in low or ("geo" in low and "blocked" in low):
        return ("Video is geo-restricted or blocked in this region", diag)
    if (
        "video unavailable" in low
        or "this video is unavailable" in low
        or "private video" in low
        or "has been removed" in low
        or "does not exist" in low
    ):
        return ("Video is unavailable, private, or removed", diag)
    if "requested format is not available" in low or "only images are available" in low:
        return ("No compatible video/audio formats available for this URL", diag)
    if "does not pass filter" in low:
        return ("Video is a live stream or exceeds duration limit", diag)
    if "http error 403" in low:
        return ("YouTube returned HTTP 403 Forbidden (access or stream challenge rejected)", diag)
    if "http error 429" in low or "too many requests" in low:
        return ("YouTube rate-limited requests (HTTP 429); try again later", diag)
    if re.search(r"http error (404|5\d\d)", low):
        return ("Remote server returned an HTTP error during download", diag)
    if "timed out" in low or "timeout" in low:
        return ("Download timed out waiting for remote server", diag)
    if any(
        k in low
        for k in (
            "name resolution",
            "failed to resolve",
            "connection refused",
            "network is unreachable",
            "dns",
        )
    ):
        return ("Network or DNS failure while contacting YouTube", diag)
    if any(k in low for k in ("merger", "postprocessing", "ffmpeg", "ffprobe")):
        return ("FFmpeg failed while merging downloaded video and audio streams", diag)
    if "unable to extract" in low or "extractorerror" in low:
        return ("YouTube extractor failed to parse video metadata", diag)
    err_lines = [ln for ln in diag.splitlines() if "error:" in ln.lower()]
    tail = err_lines[-1] if err_lines else (diag.splitlines()[-1] if diag else "")
    msg = f"yt-dlp failed (exit {exit_code})" + (f": {tail}" if tail else "")
    return msg[:240], diag


ALLOWED_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"})
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def validate_youtube_url(url: str) -> tuple[str, str]:
    """Strictly validate a YouTube URL and return (video_id, canonical_url)."""
    if not url or len(url) > 512 or any(ord(c) < 32 for c in url):
        raise ForgeError("Malformed YouTube URL")
    parsed = urlsplit(url.strip())
    if parsed.scheme != "https":
        raise ForgeError("Only HTTPS YouTube URLs are supported")
    if parsed.username or parsed.password:
        raise ForgeError("Credentials in URL are not permitted")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise ForgeError("Unsupported YouTube host")
    if parsed.port not in (None, 443):
        raise ForgeError("Unsupported URL port")

    video_id: str | None = None
    path = parsed.path.rstrip("/")
    if host == "youtu.be":
        candidate = path.lstrip("/")
        if "/" not in candidate and VIDEO_ID_RE.fullmatch(candidate):
            video_id = candidate
    else:
        if path == "/watch":
            qs = parse_qs(parsed.query, keep_blank_values=False)
            vals = qs.get("v", [])
            if len(vals) == 1 and VIDEO_ID_RE.fullmatch(vals[0]):
                video_id = vals[0]
        else:
            for prefix in ("/shorts/", "/embed/", "/live/"):
                if path.startswith(prefix):
                    candidate = path[len(prefix) :]
                    if "/" not in candidate and VIDEO_ID_RE.fullmatch(candidate):
                        video_id = candidate
                    break

    if not video_id:
        raise ForgeError("URL must identify a single valid YouTube video")
    return video_id, f"https://www.youtube.com/watch?v={video_id}"


def is_public_ip(ip_str: str) -> bool:
    """Return True only if ip_str is a globally routable public IP address."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return (
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def resolve_public_ips(host: str, port: int) -> list[str]:
    """Resolve host to IP addresses and reject if any resolved address is non-public."""
    if not host or port <= 0 or port > 65535:
        raise ForgeError("Invalid proxy target host or port")
    # Reject raw non-public IP literals immediately.
    try:
        ipaddress.ip_address(host)
        if not is_public_ip(host):
            raise ForgeError("Blocked non-public IP address")
        return [host]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ForgeError("DNS resolution failed") from exc
    ips: list[str] = []
    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = str(sockaddr[0])
        if not is_public_ip(ip):
            raise ForgeError("Blocked non-public resolved IP address")
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise ForgeError("No public IP addresses resolved")
    return ips


class PublicIPProxy:
    """Local HTTP/CONNECT proxy that enforces DNS-pinned public-IP egress and byte caps."""

    def __init__(self, max_bytes: int, socket_timeout: float = 15.0) -> None:
        self.max_bytes = max_bytes
        self.socket_timeout = socket_timeout
        self.bytes_transferred = 0
        self.blocked_requests: list[str] = []
        self.port = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop_event: asyncio.Event | None = None

    def start(self) -> int:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=5):
            raise ForgeError("Failed to start egress proxy")
        return self.port

    def stop(self) -> None:
        if self._loop and self._stop_event:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self) -> None:
        asyncio.run(self._serve())

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = server.sockets[0]
        self.port = int(sock.getsockname()[1])
        self._ready.set()
        await self._stop_event.wait()
        server.close()
        await server.wait_closed()

    async def _pipe(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                data = await asyncio.wait_for(reader.read(65536), timeout=self.socket_timeout)
                if not data:
                    break
                self.bytes_transferred += len(data)
                if self.bytes_transferred > self.max_bytes:
                    raise ForgeError("Proxy bandwidth/byte limit exceeded")
                writer.write(data)
                await writer.drain()
        except (OSError, TimeoutError, ForgeError):
            pass
        finally:
            try:
                writer.close()
            except OSError:
                pass

    async def _handle_client(
        self, client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter
    ) -> None:
        remote_writer: asyncio.StreamWriter | None = None
        try:
            raw_line = await asyncio.wait_for(client_reader.readline(), timeout=self.socket_timeout)
            if not raw_line:
                return
            line = raw_line.decode("latin-1").strip()
            parts = line.split()
            if len(parts) < 3:
                client_writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                return
            method, target, _proto = parts[0].upper(), parts[1], parts[2]

            # Drain headers
            headers: list[bytes] = []
            while True:
                hdr = await asyncio.wait_for(client_reader.readline(), timeout=self.socket_timeout)
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
                if len(headers) < 128:
                    headers.append(hdr)

            if method == "CONNECT":
                host, _, port_str = target.rpartition(":")
                host = host.strip("[]")
                try:
                    port = int(port_str)
                except ValueError:
                    client_writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                    return
                if port != 443:
                    self.blocked_requests.append(f"port:{host}:{port}")
                    client_writer.write(b"HTTP/1.1 403 Forbidden\r\n\r\n")
                    return
                try:
                    ips = await asyncio.to_thread(resolve_public_ips, host, port)
                except ForgeError:
                    self.blocked_requests.append(f"ssrf:{host}:{port}")
                    client_writer.write(b"HTTP/1.1 403 Forbidden\r\n\r\n")
                    return
                remote_reader, remote_writer = await asyncio.wait_for(
                    asyncio.open_connection(ips[0], port), timeout=self.socket_timeout
                )
                client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await client_writer.drain()
                await asyncio.gather(
                    self._pipe(client_reader, remote_writer),
                    self._pipe(remote_reader, client_writer),
                )
            else:
                # Reject plain HTTP proxy requests or non-https targets to prevent downgrade/SSRF.
                self.blocked_requests.append(f"method:{method}:{target[:80]}")
                client_writer.write(b"HTTP/1.1 403 Forbidden\r\n\r\n")
        except (OSError, TimeoutError, ValueError):
            pass
        finally:
            if remote_writer is not None:
                try:
                    remote_writer.close()
                except OSError:
                    pass
            try:
                client_writer.close()
            except OSError:
                pass


def _sanitize_text(value: object, limit: int = 240) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value or "")).strip()
    return text[:limit]


def ingest_youtube(
    url: str,
    directory: Path,
    max_bytes: int,
    max_duration: float,
    *,
    max_rate: str = "10M",
    timeout: float = 600,
    cache_dir: Path | None = None,
    on_progress: Callable[[str], None] | None = None,
    **kwargs,
) -> tuple[Path, str, dict]:
    """Download an authorized YouTube video via isolated yt-dlp + DNS-pinned public-IP proxy."""
    video_id, canonical_url = validate_youtube_url(url)
    ytdlp_bin = find_ytdlp()
    if ytdlp_bin is None:
        raise RemoteIngestError("Missing executable: yt-dlp")
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise RemoteIngestError(
            "Missing executable: ffmpeg/ffprobe required for merging and validation"
        )
    require_space(directory, min(max_bytes, 512 * 1024**2))

    # Check safe download cache keyed by video_id if provided.
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        cached_media = cache_dir / f"{video_id}.media"
        cached_prov = cache_dir / f"{video_id}.prov.json"
        if (
            cached_media.is_file()
            and not cached_media.is_symlink()
            and cached_prov.is_file()
            and not cached_prov.is_symlink()
        ):
            if cached_media.stat().st_size <= max_bytes:
                if on_progress is not None:
                    on_progress("download (cached)")
                destination = directory / "source.media"
                shutil.copy2(cached_media, destination)
                meta = probe(destination, **kwargs)
                if meta["duration"] <= max_duration * US:
                    sha_cached = hashlib.sha256()
                    with destination.open("rb") as f:
                        while block := f.read(1024**2):
                            if kwargs.get("cancelled", lambda: False)():
                                destination.unlink(missing_ok=True)
                                raise Cancelled("Job cancelled")
                            sha_cached.update(block)
                    prov = json.loads(cached_prov.read_text())
                    meta["provenance"] = {**prov, "cache_hit": True}
                    return destination, sha_cached.hexdigest(), meta
                destination.unlink(missing_ok=True)

    dl_dir = directory / "yt_download"
    dl_dir.mkdir(mode=0o700)
    isolated_home = directory / "yt_home"
    isolated_home.mkdir(mode=0o700)

    def _report(line: str) -> None:
        if on_progress is not None:
            cleaned = _sanitize_text(line, 64)
            if cleaned.startswith("download:"):
                on_progress("download " + cleaned.removeprefix("download:").strip())

    js_rt = detect_js_runtime()
    proxy = PublicIPProxy(max_bytes=max_bytes * 2)
    port = proxy.start()
    error_sink: list[str] = []
    yt_stdout = ""
    try:
        if on_progress is not None:
            on_progress("download starting")
        proxy_url = f"http://127.0.0.1:{port}"
        clean_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(isolated_home),
            "TMPDIR": str(dl_dir),
            "LC_ALL": "C.UTF-8",
            "LANG": "C.UTF-8",
            "HTTP_PROXY": proxy_url,
            "HTTPS_PROXY": proxy_url,
            "ALL_PROXY": proxy_url,
        }
        cmd = [
            ytdlp_bin,
            "--no-config",
            "--no-config-locations",
            "--no-cache-dir",
            "--no-exec",
            "--no-playlist",
            "--playlist-items",
            "1",
            "--downloader",
            "native",
            "--proxy",
            proxy_url,
            "--socket-timeout",
            "15",
            "--max-filesize",
            str(max_bytes),
            "--limit-rate",
            max_rate,
            "--match-filter",
            f"!is_live & duration <= {int(max_duration)}",
            "--format",
            "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080][ext=mp4]/b[ext=mp4]/bv*+ba/b",
            "--merge-output-format",
            "mp4",
            "--restrict-filenames",
            "--write-info-json",
            "--print",
            "after_move:filepath",
            "--newline",
            "--progress",
            "--progress-template",
            "download:%(progress._percent_str)s %(progress._speed_str)s ETA %(progress._eta_str)s",
            "--paths",
            str(dl_dir),
            "-o",
            "%(id)s.%(ext)s",
        ]
        if js_rt["supported"] and js_rt["name"] and js_rt["path"]:
            cmd += ["--js-runtimes", f"{js_rt['name']}:{js_rt['path']}"]
        cmd += ["--", canonical_url]
        try:
            yt_stdout = run(
                cmd,
                env=clean_env,
                timeout=timeout,
                on_progress=_report,
                error_sink=error_sink,
                **kwargs,
            )
        except Cancelled:
            raise
        except ForgeError as exc:
            if "Process timeout" in str(exc):
                raise RemoteIngestError("Download timed out waiting for remote server") from exc
            if "Process memory limit exceeded" in str(exc):
                raise RemoteIngestError("yt-dlp exceeded process memory limit") from exc
            if "Process log limit exceeded" in str(exc):
                raise RemoteIngestError("yt-dlp exceeded log output limit") from exc
            exit_m = re.search(r"exit (\d+)", str(exc))
            code = int(exit_m.group(1)) if exit_m else 1
            raw_out = "\n".join(error_sink)
            msg, diag = classify_ytdlp_error(raw_out, code, blocked=bool(proxy.blocked_requests))
            raise RemoteIngestError(msg, diag) from exc
    except BaseException:
        shutil.rmtree(dl_dir, ignore_errors=True)
        raise
    finally:
        proxy.stop()
        shutil.rmtree(isolated_home, ignore_errors=True)

    if proxy.blocked_requests:
        shutil.rmtree(dl_dir, ignore_errors=True)
        raise RemoteIngestError(
            "Remote download attempted blocked non-public or non-HTTPS egress",
            "; ".join(proxy.blocked_requests[:5]),
        )

    # Prefer documented yt-dlp post-merge filepath (`--print after_move:filepath`).
    downloaded: Path | None = None
    dl_root = dl_dir.resolve()
    for line in reversed(yt_stdout.splitlines()):
        cand_str = line.strip()
        if not cand_str or cand_str.startswith("download:"):
            continue
        cand = Path(cand_str)
        if not cand.is_symlink() and cand.is_file() and cand.resolve().parent == dl_root:
            downloaded = cand
            break

    if downloaded is None:
        media_files = [
            p
            for p in dl_dir.iterdir()
            if p.is_file()
            and not p.is_symlink()
            and not p.name.endswith((".info.json", ".part", ".ytdl"))
        ]
        if len(media_files) == 1:
            downloaded = media_files[0]

    if downloaded is None:
        has_part = any(p.name.endswith(".part") for p in dl_dir.iterdir())
        shutil.rmtree(dl_dir, ignore_errors=True)
        if has_part:
            raise RemoteIngestError(
                "Download incomplete or aborted (file size limit or interrupted stream)",
                sanitize_diagnostic(yt_stdout),
            )
        raise RemoteIngestError(
            "Video did not produce a valid media file (live stream, duration filter, or size limit)",
            sanitize_diagnostic(yt_stdout),
        )

    if downloaded.stat().st_size > max_bytes:
        shutil.rmtree(dl_dir, ignore_errors=True)
        raise RemoteIngestError("Downloaded media exceeds size limit")

    # Parse provenance safely if present.
    provenance: dict[str, object] = {
        "source_type": "youtube",
        "video_id": video_id,
        "canonical_url": canonical_url,
        "downloaded_at": time.time(),
        "cache_hit": False,
    }
    info_path = dl_dir / f"{video_id}.info.json"
    if info_path.is_file() and not info_path.is_symlink() and info_path.stat().st_size < 5_000_000:
        try:
            info = json.loads(info_path.read_text(errors="replace"))
            provenance["title"] = _sanitize_text(info.get("title"))
            provenance["uploader"] = _sanitize_text(info.get("uploader"))
            provenance["extractor"] = _sanitize_text(info.get("extractor"))
        except (ValueError, OSError):
            pass

    destination = directory / "source.media"
    downloaded.replace(destination)
    shutil.rmtree(dl_dir, ignore_errors=True)

    # Verify actual media content with ffprobe (never trust extension).
    if on_progress is not None:
        on_progress("download verifying")
    meta = probe(destination, **kwargs)
    if meta["duration"] > max_duration * US:
        destination.unlink(missing_ok=True)
        raise ForgeError("Downloaded source exceeds duration limit")

    sha = hashlib.sha256()
    with destination.open("rb") as f:
        while block := f.read(1024**2):
            if kwargs.get("cancelled", lambda: False)():
                destination.unlink(missing_ok=True)
                raise Cancelled("Job cancelled")
            sha.update(block)
    meta["provenance"] = provenance

    if cache_dir is not None:
        require_space(cache_dir, destination.stat().st_size)
        nonce = uuid.uuid4().hex[:12]
        tmp_cache = cache_dir / f"{video_id}.{nonce}.tmp"
        tmp_prov = cache_dir / f"{video_id}.{nonce}.prov.tmp"
        try:
            shutil.copy2(destination, tmp_cache)
            os.chmod(tmp_cache, 0o600)
            tmp_cache.replace(cache_dir / f"{video_id}.media")
            tmp_prov.write_text(json.dumps(provenance, indent=2) + "\n")
            os.chmod(tmp_prov, 0o600)
            tmp_prov.replace(cache_dir / f"{video_id}.prov.json")
        except BaseException:
            tmp_cache.unlink(missing_ok=True)
            tmp_prov.unlink(missing_ok=True)
            raise

    return destination, sha.hexdigest(), meta
