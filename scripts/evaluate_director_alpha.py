"""Repeated same-model requests; schema validity is not editorial quality."""

import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from reelforge.context_pack import build_intelligence_package
from reelforge.core import Clip, Transcript
from reelforge.director import run_director
from reelforge.providers import OllamaProvider

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence/phase10_1"


async def main():
    source = next((ROOT / "evidence/phase6/jobs").glob("*/intelligence_package.json"))
    data = json.loads(source.read_text())
    transcript_data = json.loads((source.parent / "transcript.json").read_text())
    duration = round(data["source_duration_s"] * 1e6)
    transcript = Transcript.parse(transcript_data, duration)
    clips = [
        Clip(
            round(c["start_s"] * 1e6),
            round(c["end_s"] * 1e6),
            c["baseline_score"],
            c["reasons"],
            c["text"],
        )
        for c in data["candidates"]
    ]
    meta = {
        "duration": duration,
        "video": {"width": data["source_width"], "height": data["source_height"]},
    }
    package = build_intelligence_package(
        meta=meta, transcript=transcript, clips=clips, vision_plans=[], topic=""
    )
    old = OUT / "baseline_director.py"
    old.write_bytes(
        subprocess.check_output(["git", "show", "0dad894:src/reelforge/director.py"], cwd=ROOT)
    )
    spec = importlib.util.spec_from_file_location("reelforge._baseline_director", old)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    results = []
    for variant, runner in [("baseline", module.run_director), ("compact_schema", run_director)]:
        for i in range(10):
            provider = OllamaProvider(model="qwen2.5:3b", unload_after_infer=True)
            try:
                plan, stats = await runner(
                    provider,
                    package,
                    candidates=clips,
                    transcript=transcript,
                    duration_us=duration,
                    default_framing="fit",
                    default_preset="clean_minimal",
                    quality="balanced",
                    timeout=60,
                    max_tokens=1024,
                    model_name="qwen2.5:3b",
                )
                row = {
                    "variant": variant,
                    "trial": i,
                    "valid": True,
                    "ids": [c.candidate_id for c in plan.clips],
                    "stats": stats,
                }
            except Exception as exc:
                row = {"variant": variant, "trial": i, "valid": False, "error": str(exc)}
            finally:
                await provider.close()
            results.append(row)
            (OUT / "director_trials.json").write_text(json.dumps(results, indent=2))
            print(row, flush=True)
    old.unlink()


if __name__ == "__main__":
    asyncio.run(main())
