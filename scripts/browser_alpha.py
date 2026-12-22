"""Browser smoke/integration against a separately installed wheel's Studio."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

p = argparse.ArgumentParser()
p.add_argument("--url", default="http://127.0.0.1:18765")
p.add_argument("--out", type=Path, default=Path("evidence/phase10_1/browser"))
args = p.parse_args()
args.out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path="/usr/bin/chromium", headless=True, args=["--no-sandbox"]
    )
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    errors = []
    requests = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: requests.append(r.url.split("?")[0]))
    page.goto(args.url)
    page.get_by_role("heading", name="Studio Dashboard", exact=True).wait_for(timeout=30000)
    for name in ["Import", "Jobs", "Hardware", "Settings"]:
        page.get_by_role("navigation").get_by_role("button", name=name, exact=True).click()
        page.wait_for_timeout(1500)
        page.screenshot(path=str(args.out / (name.lower() + ".png")))
    page.get_by_role("navigation").get_by_role("button", name="Jobs", exact=True).click()
    page.wait_for_timeout(2000)
    before = len(requests)
    page.wait_for_timeout(10000)
    idle_requests = requests[before:]
    assert not any("/jobs" in url for url in idle_requests), idle_requests
    assert not errors, errors
    (args.out / "report.json").write_text(
        json.dumps(
            {
                "errors": errors,
                "idle_jobs_requests": idle_requests,
                "navigation": ["Dashboard", "Import", "Jobs", "Hardware", "Settings"],
                "result": "passed",
            },
            indent=2,
        )
    )
    browser.close()
