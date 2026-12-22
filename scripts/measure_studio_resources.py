"""Measure Studio backend and desktop shell resource use (idle, no models loaded).

Spawns the real processes, waits for readiness, samples CPU time and RSS, then
shuts them down and checks for leftovers. Output is JSON on stdout.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[1]
CLI = REPO / ".venv/bin/reelforge"
DESKTOP = REPO / "studio/src-tauri/target/debug/reelforge-studio"
PORT = 8897


def tree(proc: psutil.Process) -> list[psutil.Process]:
    try:
        return [proc, *proc.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []


def sample(proc: psutil.Process, seconds: float) -> dict:
    procs = tree(proc)
    cpu0 = sum(p.cpu_times().user + p.cpu_times().system for p in procs if p.is_running())
    rss0 = sum(p.memory_info().rss for p in procs if p.is_running())
    time.sleep(seconds)
    procs = tree(proc)
    alive = [p for p in procs if p.is_running()]
    cpu1 = sum(p.cpu_times().user + p.cpu_times().system for p in alive)
    rss1 = sum(p.memory_info().rss for p in alive)
    return {
        "window_s": seconds,
        "processes": len(alive),
        "avg_cpu_percent": round((cpu1 - cpu0) / seconds * 100, 2),
        "rss_mib_start": round(rss0 / 1024 / 1024, 1),
        "rss_mib_end": round(rss1 / 1024 / 1024, 1),
        "fds": sum(p.num_fds() for p in alive if hasattr(p, "num_fds")),
    }


def wait_http(url: str, timeout: float) -> float:
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return time.monotonic() - started
        except OSError:
            time.sleep(0.1)
    raise TimeoutError(url)


def backend() -> dict:
    t0 = time.monotonic()
    proc = subprocess.Popen(
        [str(CLI), "studio", "--no-open", "--port", str(PORT)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    startup = wait_http(f"http://127.0.0.1:{PORT}/api/v1/health", 60)
    ps = psutil.Process(proc.pid)
    idle = sample(ps, 8)
    proc.send_signal(signal.SIGTERM)
    proc.wait(timeout=15)
    shutdown = time.monotonic() - t0 - startup - idle["window_s"]
    return {
        "startup_s": round(startup, 2),
        "idle": idle,
        "shutdown_s": round(shutdown, 2),
    }


def desktop() -> dict:
    if not DESKTOP.is_file():
        return {"available": False}
    env = dict(os.environ)
    env["REELFORGE_BIN"] = str(CLI)
    proc = subprocess.Popen(
        [str(DESKTOP)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    time.sleep(10)  # window creation + backend start + SPA load
    ps = psutil.Process(proc.pid)
    idle = sample(ps, 8)
    proc.send_signal(signal.SIGKILL)
    proc.wait(timeout=15)
    time.sleep(3)
    leftover = [
        p.pid
        for p in psutil.process_iter(["pid", "cmdline"])
        if "--port" in (p.info["cmdline"] or [])
        and "reelforge" in " ".join(p.info["cmdline"] or [])
    ]
    return {
        "available": True,
        "after_start_s": 18,
        "idle": idle,
        "leftover_backends_after_sigkill": leftover,
    }


if __name__ == "__main__":
    result = {"backend": backend(), "desktop": desktop()}
    print(json.dumps(result, indent=2))
