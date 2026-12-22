"""Standalone active end-to-end endurance runner. Never deletes pre-existing work."""

import argparse
import json
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[1]


def size(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=3600)
    ap.add_argument("--work", type=Path, default=REPO / "evidence/phase10_1/work")
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="soak-", dir=args.work))
    root = work / "root"
    started = time.monotonic()
    log = []
    samples = []
    baseline = size(work)
    known_children = set()
    cli = str(REPO / ".venv/bin/reelforge")
    while time.monotonic() - started < args.duration:
        i = len(log)
        mode = ["uncached", "cached", "multi", "cancel", "provider_fallback", "provider_strict"][
            i % 6
        ]
        if mode == "uncached" and (root / "cache").exists():
            for p in (root / "cache").glob("*.json"):
                if p.is_file() and not p.is_symlink():
                    p.unlink()
        command = [
            cli,
            "--root",
            str(root),
            "generate",
            str(REPO / "evidence/fixture.mp4"),
            "--model",
            str(REPO / "evidence/models/small.en"),
            "--minimum",
            "8",
            "--maximum",
            "20",
            "--count",
            "2" if mode == "multi" else "1",
            "--device",
            "cuda",
            "--encoder",
            "libx264" if i % 12 == 2 else "h264_nvenc",
        ]
        if mode.startswith("provider"):
            command += [
                "--provider",
                "compatible",
                "--provider-url",
                "http://127.0.0.1:1/v1",
                "--provider-model",
                "deliberately-unavailable",
                "--fallback-policy",
                "strict" if mode == "provider_strict" else "deterministic",
            ]
        t0 = time.monotonic()
        cancel_sent = False
        with (work / "stdout.log").open("w") as stdout, (work / "stderr.log").open("w") as stderr:
            proc = subprocess.Popen(command, stdout=stdout, stderr=stderr)
            monitor = psutil.Process(proc.pid)
            while proc.poll() is None:
                now = time.monotonic()
                sample = {
                    "t": now - started,
                    "iteration": i,
                    "rss": 0,
                    "pss": 0,
                    "fds": 0,
                    "cpu_seconds": 0.0,
                    "children": 0,
                }
                try:
                    children = monitor.children(recursive=True)
                    sample["children"] = len(children)
                    for p in [monitor, *children]:
                        try:
                            if p.pid != proc.pid:
                                known_children.add((p.pid, p.create_time()))
                            sample["rss"] += p.memory_info().rss
                            sample["pss"] += p.memory_full_info().pss
                            sample["fds"] += p.num_fds()
                            cpu = p.cpu_times()
                            sample["cpu_seconds"] += cpu.user + cpu.system
                        except psutil.Error:
                            pass
                except psutil.Error:
                    pass
                gpu = subprocess.run(
                    [
                        "nvidia-smi",
                        "--query-gpu=memory.used,utilization.gpu",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                sample["gpu"] = gpu.stdout.strip() if gpu.returncode == 0 else None
                samples.append(sample)
                if mode == "cancel" and not cancel_sent and now - t0 > 3:
                    with sqlite3.connect(root / "jobs.sqlite") as db:
                        db.execute("UPDATE jobs SET cancel=1 WHERE state='running'")
                    cancel_sent = True
                if now - t0 > 600:
                    proc.terminate()
                time.sleep(0.5)
            proc.wait()
        with sqlite3.connect(root / "jobs.sqlite") as db:
            db.row_factory = sqlite3.Row
            job = dict(db.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 1").fetchone())
        directory = root / job["id"]
        entry = {
            "iteration": i,
            "mode": mode,
            "job_id": job["id"],
            "state": job["state"],
            "error": job["error"],
            "seconds": time.monotonic() - t0,
            "returncode": proc.returncode,
            "storage_bytes_before_cleanup": size(work),
        }
        for name in ["metrics.json", "outputs.json", "qa_report.json", "transcript.json"]:
            path = directory / name
            if path.exists():
                data = json.loads(path.read_text())
                entry[name] = (
                    {"engine": data.get("engine"), "warnings": data.get("warnings")}
                    if name == "transcript.json"
                    else data
                )
        entry["expected"] = job["state"] == (
            "cancelled"
            if mode == "cancel"
            else "failed"
            if mode == "provider_strict"
            else "completed"
        )
        # Only this runner's terminal job artifacts, never source fixture or another work root.
        if (
            job["state"] in {"completed", "failed", "cancelled"}
            and directory.parent == root
            and not directory.is_symlink()
        ):
            shutil.rmtree(directory)
        entry["storage_bytes_after_cleanup"] = size(work)
        log.append(entry)
        alive = []
        for pid, birth in known_children:
            try:
                p = psutil.Process(pid)
                if p.create_time() == birth and p.status() != psutil.STATUS_ZOMBIE:
                    alive.append(pid)
            except psutil.Error:
                pass
        report = {
            "requested_seconds": args.duration,
            "elapsed_seconds": time.monotonic() - started,
            "work": str(work),
            "completed": sum(x["state"] == "completed" for x in log),
            "failed": sum(x["state"] == "failed" for x in log),
            "cancelled": sum(x["state"] == "cancelled" for x in log),
            "unexpected": sum(not x["expected"] for x in log),
            "live_children_between_jobs": alive,
            "baseline_storage_bytes": baseline,
            "jobs": log,
            "samples": samples,
            "scope": "process tree sampled at ~0.5s; GPU is whole device; no idle filler; terminal artifacts cleaned",
        }
        report_path = REPO / "evidence/phase10_1/soak.json"
        temp = report_path.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2))
        temp.replace(report_path)
        print(i, mode, job["state"], round(report["elapsed_seconds"]), flush=True)
    print("COMPLETE", work, flush=True)


if __name__ == "__main__":
    main()
