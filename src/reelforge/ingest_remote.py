"""Hardened YouTube ingestion with DNS-pinned public-IP egress proxy and yt-dlp isolation."""

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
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
    if shutil.which("yt-dlp") is None:
        raise ForgeError("Missing executable: yt-dlp")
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

    proxy = PublicIPProxy(max_bytes=max_bytes * 2)
    port = proxy.start()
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
            "yt-dlp",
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
            "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
            "--merge-output-format",
            "mp4",
            "--restrict-filenames",
            "--write-info-json",
            "--newline",
            "--progress",
            "--progress-template",
            "download:%(progress._percent_str)s %(progress._speed_str)s ETA %(progress._eta_str)s",
            "--no-warnings",
            "--paths",
            str(dl_dir),
            "-o",
            "%(id)s.%(ext)s",
            "--",
            canonical_url,
        ]
        run(cmd, env=clean_env, timeout=timeout, on_progress=_report, **kwargs)
    except BaseException:
        shutil.rmtree(dl_dir, ignore_errors=True)
        raise
    finally:
        proxy.stop()
        shutil.rmtree(isolated_home, ignore_errors=True)

    if proxy.blocked_requests:
        shutil.rmtree(dl_dir, ignore_errors=True)
        raise ForgeError("Remote download attempted blocked non-public or non-HTTPS egress")

    # Locate downloaded media file (ignore .info.json, reject symlinks).
    media_files = [
        p
        for p in dl_dir.iterdir()
        if p.is_file() and not p.is_symlink() and not p.name.endswith(".info.json")
    ]
    if len(media_files) != 1:
        shutil.rmtree(dl_dir, ignore_errors=True)
        raise ForgeError("YouTube download produced no valid single media file")

    downloaded = media_files[0]
    if downloaded.stat().st_size > max_bytes:
        shutil.rmtree(dl_dir, ignore_errors=True)
        raise ForgeError("Downloaded media exceeds size limit")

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
