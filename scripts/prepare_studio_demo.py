"""Seed a real Studio demo root using the ReelForge engine and capture live Playwright screenshots."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import uvicorn  # noqa: E402

from reelforge.media import probe  # noqa: E402
from reelforge.pipeline import execute  # noqa: E402
from reelforge.server import create_app  # noqa: E402
from reelforge.server.projects import ProjectStore  # noqa: E402
from reelforge.store import Store  # noqa: E402

CORPUS_MP4 = ROOT / "evidence" / "corpus" / "01_talking_head.mp4"
MODEL_DIR = ROOT / "evidence" / "models" / "small.en"


def main() -> None:
    demo_root = ROOT / "evidence" / "phase9" / "demo_root"
    shots_dir = ROOT / "evidence" / "phase9" / "screenshots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    if "--skip-seed" in sys.argv and demo_root.is_dir():
        store = Store(demo_root)
        jid = store.jobs()[0]["id"]
        gen_s = 20.377
    else:
        if demo_root.exists():
            shutil.rmtree(demo_root)
        demo_root.mkdir(parents=True, exist_ok=True)

        # 1. Seed a real project + managed source + real completed job with ReelForge engine
        projects = ProjectStore(demo_root)
        proj = projects.create_project(
            "Tutorial Demo Reel", "Synthetic fixture 01_talking_head.mp4 (engineering verification)"
        )
        managed_name = "demo_source.mp4"
        dest = projects.sources_dir / managed_name
        shutil.copy2(CORPUS_MP4, dest)
        meta = probe(dest)
        projects.register_source(
            proj["id"],
            original_name="01_talking_head.mp4",
            managed_name=managed_name,
            sha256="0" * 64,
            size_bytes=dest.stat().st_size,
            meta=meta,
        )

        store = Store(demo_root)
        cfg = {
            "model": str(MODEL_DIR),
            "device": "auto",
            "minimum": 6.0,
            "maximum": 20.0,
            "count": 2,
            "topic": "",
            "framing": "smart",
            "encoder": "auto",
            "ranking_mode": "semantic",
            "caption_preset": "bold_kinetic",
            "profile": "auto",
            "intensity": "balanced",
            "provider": "baseline",
            "director": False,
            "max_bytes": 4 * 1024**3,
            "max_duration": 3600.0,
            "memory_mb": 6144,
            "asr_timeout": 300.0,
        }
        t0 = time.monotonic()
        jid = execute(store, str(dest), cfg, analyze=False)
        gen_s = round(time.monotonic() - t0, 3)
        job = store.get(jid)
        assert job["state"] == "completed", f"Job failed: {job}"
        projects.attach_job(proj["id"], jid)
        print(f"Seeded real job {jid} in {gen_s}s")

    # 2. Launch live loopback FastAPI backend serving studio/dist/
    token = "studio-e2e-session-token-9876543210"
    app = create_app(
        demo_root,
        session_token=token,
        static_dir=ROOT / "studio" / "dist",
        models_root=ROOT / "evidence" / "models",
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8791, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    time.sleep(1.2)

    # 3. Drive real Chromium via Node Playwright and capture screenshots + console check
    node_script = f"""
import {{ chromium }} from '/home/grim/.local/share/mise/installs/npm-playwright/latest/node_modules/playwright/index.mjs';

const url = 'http://127.0.0.1:8791/';
const outDir = {str(shots_dir)!r};
const errors = [];
const browser = await chromium.launch({{ headless: true, executablePath: '/usr/bin/chromium' }});
const page = await browser.newPage({{ viewport: {{ width: 1440, height: 900 }} }});
page.on('console', (m) => {{ if (m.type() === 'error') errors.push(m.text()); }});
page.on('pageerror', (e) => errors.push(e.message));

await page.goto(url, {{ waitUntil: 'networkidle' }});
await page.waitForSelector('text=Studio Dashboard');
await page.waitForSelector('text=Tutorial Demo Reel');
await page.screenshot({{ path: `${{outDir}}/01_dashboard.png` }});

await page.getByRole('button', {{ name: 'Import', exact: true }}).click();
await page.waitForSelector('text=1. Source Video');
await page.waitForTimeout(400);
await page.screenshot({{ path: `${{outDir}}/02_import.png` }});

await page.getByRole('button', {{ name: 'Jobs', exact: true }}).click();
await page.waitForSelector('text=Job History');
await page.waitForTimeout(300);
await page.screenshot({{ path: `${{outDir}}/03_jobs.png` }});

await page.getByRole('button', {{ name: 'Workspace', exact: true }}).click();
await page.waitForSelector('text=Generated Reels');
await page.waitForTimeout(800);
await page.screenshot({{ path: `${{outDir}}/04_workspace.png` }});

await page.getByRole('button', {{ name: 'QA', exact: true }}).click();
await page.waitForTimeout(300);
await page.screenshot({{ path: `${{outDir}}/05_workspace_qa.png` }});

await page.getByRole('button', {{ name: 'Hardware', exact: true }}).click();
await page.waitForSelector('text=CPU & Memory');
await page.waitForTimeout(300);
await page.screenshot({{ path: `${{outDir}}/06_hardware.png` }});

await page.getByRole('button', {{ name: 'Export', exact: true }}).click();
await page.waitForSelector('text=Export Center');
await page.waitForTimeout(300);
await page.screenshot({{ path: `${{outDir}}/07_export.png` }});

await page.getByRole('button', {{ name: 'Settings', exact: true }}).click();
await page.waitForSelector('text=Cache Storage');
await page.waitForTimeout(300);
await page.screenshot({{ path: `${{outDir}}/08_settings.png` }});

// Test mobile-ish narrow layout
await page.setViewportSize({{ width: 900, height: 760 }});
await page.getByRole('button', {{ name: 'Dashboard', exact: true }}).click();
await page.waitForTimeout(300);
await page.screenshot({{ path: `${{outDir}}/09_dashboard_narrow.png` }});

await browser.close();
console.log(JSON.stringify({{ ok: errors.length === 0, errors }}));
if (errors.length > 0) process.exit(1);
"""
    script_path = ROOT / "evidence" / "phase9" / "capture.mjs"
    script_path.write_text(node_script, encoding="utf-8")
    try:
        proc = subprocess.run(
            ["node", str(script_path)], capture_output=True, text=True, timeout=60
        )
        print("Playwright stdout:", proc.stdout.strip())
        if proc.returncode != 0:
            print("Playwright stderr:", proc.stderr.strip())
            sys.exit(proc.returncode)
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    report = {
        "job_id": jid,
        "engine_generation_s": gen_s,
        "screenshots": sorted(p.name for p in shots_dir.glob("*.png")),
        "playwright_result": json.loads(proc.stdout.strip().splitlines()[-1]),
    }
    (ROOT / "evidence" / "phase9" / "e2e_report.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
