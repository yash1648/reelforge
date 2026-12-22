"""Bounded, cancellable process groups; never execute a shell."""

import ctypes
import os
import resource
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import psutil

from .core import Cancelled, ForgeError


def run(
    args: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float = 300,
    cancelled: Callable[[], bool] = lambda: False,
    metrics: list | None = None,
    memory_mb: int = 6144,
    output_limit: int = 8_000_000,
    on_progress: Callable[[str], None] | None = None,
    error_sink: list[str] | None = None,
) -> str:
    parent = os.getpid()

    def child_limits():
        # Linux CLI worker: terminate on parent death, even when the parent is SIGKILLed.
        libc = ctypes.CDLL(None)
        if libc.prctl(1, signal.SIGKILL) != 0 or os.getppid() != parent:
            os._exit(125)
        resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024**3, 2 * 1024**3))

    started = time.monotonic()
    last_progress_at = 0.0
    last_progress_line = ""
    peak = 0
    cpu = 0.0
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            proc = subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                start_new_session=True,
                preexec_fn=child_limits,
            )
        except FileNotFoundError as exc:
            raise ForgeError(f"Missing executable: {Path(args[0]).name}") from exc
        try:
            monitor = psutil.Process(proc.pid)
            while proc.poll() is None:
                if cancelled():
                    raise Cancelled("Job cancelled")
                if time.monotonic() - started > timeout:
                    raise ForgeError("Process timeout")
                rss, used = 0, 0.0
                for child in [monitor, *monitor.children(recursive=True)]:
                    try:
                        rss += child.memory_info().rss
                        times = child.cpu_times()
                        used += times.user + times.system
                    except psutil.Error:
                        pass
                peak = max(peak, rss)
                cpu = max(cpu, used)
                if rss > memory_mb * 1024**2:
                    raise ForgeError("Process memory limit exceeded")
                if os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size > output_limit:
                    raise ForgeError("Process log limit exceeded")
                if on_progress is not None and time.monotonic() - last_progress_at >= 0.5:
                    last_progress_at = time.monotonic()
                    fsize = os.fstat(out.fileno()).st_size
                    if fsize > 0:
                        out.seek(max(0, fsize - 512))
                        lines = [
                            ln.strip()
                            for ln in out.read(512).decode(errors="replace").splitlines()
                            if ln.strip()
                        ]
                        if lines and lines[-1] != last_progress_line:
                            last_progress_line = lines[-1]
                            on_progress(last_progress_line[:120])
                time.sleep(0.05)
            out.seek(0)
            result = out.read(output_limit).decode(errors="replace")
            err.seek(0)
            errors = err.read(output_limit).decode(errors="replace")
            if proc.returncode:
                if error_sink is not None:
                    error_sink.append(result)
                    error_sink.append(errors)
                # Do not persist command arguments, URLs, credentials or stderr.
                raise ForgeError(f"{Path(args[0]).name} failed (exit {proc.returncode})")
            if "Glyph 0x" in errors and "not found" in errors:
                raise ForgeError("Caption font cannot render one or more glyphs")
            return result
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            if metrics is not None:
                wall = time.monotonic() - started
                metrics.append(
                    {
                        "executable": Path(args[0]).name,
                        "wall_seconds": wall,
                        "sampled_peak_rss_bytes": peak,
                        "sampled_cpu_seconds": cpu,
                        "sampled_cpu_percent": cpu / wall * 100,
                        "gpu_utilization": None,
                        "exit_code": proc.returncode,
                    }
                )
