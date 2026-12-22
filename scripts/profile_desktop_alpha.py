"""Measure desktop process tree at idle; no media playback or generation."""

import json
import os
import subprocess
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
env = dict(
    os.environ,
    REELFORGE_BIN=str(ROOT / ".venv/bin/reelforge"),
    REELFORGE_WORKSPACE=str(ROOT / "evidence/phase10_1/desktop-work"),
)
with (ROOT / "evidence/phase10_1/desktop.log").open("w") as log:
    proc = subprocess.Popen(
        [str(ROOT / "studio/src-tauri/target/debug/reelforge-studio")],
        env=env,
        stdout=log,
        stderr=log,
    )
    parent = psutil.Process(proc.pid)
    rows = []
    for i in range(90):
        row = {"second": i, "processes": []}
        for p in [parent, *parent.children(recursive=True)]:
            try:
                c = p.cpu_times()
                row["processes"].append(
                    {
                        "pid": p.pid,
                        "name": p.name(),
                        "rss": p.memory_info().rss,
                        "pss": p.memory_full_info().pss,
                        "cpu": c.user + c.system,
                        "fds": p.num_fds(),
                    }
                )
            except psutil.Error:
                pass
        rows.append(row)
        time.sleep(1)
    children = parent.children(recursive=True)
    proc.terminate()
    proc.wait(timeout=10)
    time.sleep(1)
    remaining = [p.pid for p in children if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]
    (ROOT / "evidence/phase10_1/desktop_profile.json").write_text(
        json.dumps(
            {
                "samples": rows,
                "remaining": remaining,
                "scope": "foreground idle desktop, warmup first 20s; other GPU workload concurrent",
            },
            indent=2,
        )
    )
