"""Sequential same-input backend comparison; machine GPU samples include desktop load."""

import json
import subprocess
import threading
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
output = root / "evidence"
results = []
for encoder in ["h264_nvenc", "libx264"]:
    samples = []
    done = threading.Event()

    def sample():
        while not done.is_set():
            try:
                result = subprocess.run(
                    [
                        "nvidia-smi",
                        "--query-gpu=utilization.gpu,memory.used",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if result.returncode == 0:
                    utilization, memory = map(int, result.stdout.strip().split(","))
                    samples.append(
                        {
                            "monotonic": time.monotonic(),
                            "gpu_percent": utilization,
                            "gpu_memory_mib": memory,
                        }
                    )
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
            done.wait(0.5)

    worker = threading.Thread(target=sample)
    worker.start()
    command = [
        str(root / ".venv/bin/reelforge"),
        "--root",
        str(output / "run"),
        "benchmark",
        str(output / "fixture.mp4"),
        "--model",
        str(output / "models/small.en"),
        "--device",
        "cpu",
        "--minimum",
        "8",
        "--maximum",
        "18",
        "--count",
        "1",
        "--encoder",
        encoder,
    ]
    started = time.monotonic()
    run = subprocess.run(command, capture_output=True, text=True)
    done.set()
    worker.join()
    result = {
        "encoder_requested": encoder,
        "wall_seconds_including_cli": time.monotonic() - started,
        "returncode": run.returncode,
        "job": json.loads(run.stdout),
        "gpu_samples": samples,
        "gpu_scope": "whole device including other applications; 500ms samples",
    }
    results.append(result)
    (output / "benchmark.json").write_text(json.dumps(results, indent=2) + "\n")
    print(encoder, result["job"]["state"], result["wall_seconds_including_cli"], flush=True)
