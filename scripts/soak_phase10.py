"""Phase 10 sustained-workload soak test.

Runs real generation jobs back-to-back for a bounded wall-clock duration while
sampling process resources. Reports measured values only; a short run is
reported as a short run, never as a completed 60-minute soak.

Usage:
    .venv/bin/python scripts/soak_phase10.py --duration 600
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "evidence" / "fixture.mp4"
MODEL = REPO / "evidence" / "models" / "small.en"


def tree_usage(proc: psutil.Process) -> tuple[int, int, int]:
    """Return (rss_bytes, fd_count, child_count) for a process tree."""
    rss = 0
    fds = 0
    children = 0
    for p in [proc, *proc.children(recursive=True)]:
        try:
            children += 1
            rss += p.memory_info().rss
            fds += p.num_fds() if hasattr(p, "num_fds") else 0
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return rss, fds, children


def dir_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=int, default=600)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--encoder", default="libx264")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--work", type=Path, default=Path("/tmp/opencode/reelforge-soak"))
    args = ap.parse_args()

    if args.work.exists():
        shutil.rmtree(args.work)
    args.work.mkdir(parents=True)
    root = args.work / "root"

    started = time.time()
    deadline = started + args.duration
    samples: list[dict] = []
    jobs = 0
    failures = 0
    cancelled = 0
    peak_rss = 0
    peak_fds = 0
    peak_children = 0
    peak_disk = 0
    log: list[dict] = []

    while time.time() < deadline:
        cmd = [
            str(REPO / ".venv/bin/reelforge"),
            "--root",
            str(root),
            "generate",
            str(FIXTURE),
            "--model",
            str(MODEL),
            "--count",
            str(args.count),
            "--minimum",
            "8",
            "--maximum",
            "20",
            "--encoder",
            args.encoder,
            "--device",
            args.device,
        ]
        t0 = time.time()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        ps = psutil.Process(proc.pid)
        # One cancellation exercise: cancel the third job after it starts.
        cancel_at = time.time() + 6 if jobs == 2 else None
        cancelled_this = False
        while proc.poll() is None:
            rss, fds, children = tree_usage(ps)
            peak_rss = max(peak_rss, rss)
            peak_fds = max(peak_fds, fds)
            peak_children = max(peak_children, children)
            samples.append({"t": time.time() - started, "rss": rss, "fds": fds})
            if cancel_at and not cancelled_this and time.time() >= cancel_at:
                # Cancel every non-terminal job through the CLI.
                jobs_json = subprocess.run(
                    [str(REPO / ".venv/bin/reelforge"), "--root", str(root), "jobs"],
                    capture_output=True,
                    text=True,
                )
                try:
                    listed = json.loads(jobs_json.stdout)
                    for job in listed:
                        if job.get("state") not in {"completed", "failed", "cancelled"}:
                            subprocess.run(
                                [
                                    str(REPO / ".venv/bin/reelforge"),
                                    "--root",
                                    str(root),
                                    "cancel",
                                    job["id"],
                                ],
                                capture_output=True,
                                text=True,
                            )
                            cancelled += 1
                except json.JSONDecodeError:
                    pass
                cancelled_this = True
            time.sleep(0.5)
        out, err = proc.communicate(timeout=120)
        elapsed = time.time() - t0
        ok = proc.returncode == 0
        if cancelled_this:
            jobs += 1
        elif ok:
            jobs += 1
        else:
            failures += 1
        peak_disk = max(peak_disk, dir_size(args.work))
        log.append({"job": jobs + failures, "rc": proc.returncode, "seconds": round(elapsed, 2)})
        if not ok and "Cancelled" not in err and "cancel" not in err.lower():
            log[-1]["stderr_tail"] = err.strip().splitlines()[-1:] or [""]

    elapsed_total = time.time() - started
    summary = {
        "requested_duration_s": args.duration,
        "actual_duration_s": round(elapsed_total, 2),
        "completed_jobs": jobs,
        "failed_jobs": failures,
        "cancelled_jobs": cancelled,
        "peak_rss_mib": round(peak_rss / 1024 / 1024, 1),
        "peak_fds": peak_fds,
        "peak_process_tree_size": peak_children,
        "peak_workdir_mib": round(peak_disk / 1024 / 1024, 1),
        "samples": len(samples),
        "encoder": args.encoder,
        "device": args.device,
        "job_log": log,
        "note": "Short runs are partial sustained tests, not the 60-minute soak.",
    }
    (args.work / "soak_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
