#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
End-to-End Playwright Verification Suite for AmanAgent OS (:8787).
Tests all 5 dashboards (Hub, Jobs, Video, App Dev, Social) for 0 console/HTTP errors
and live functional execution across every studio.
"""
from __future__ import annotations

import json
import sys
import time
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8787"


def wait_task(page, timeout: int = 90) -> dict:
    t0 = time.time()
    time.sleep(1.0)
    last = {}
    while time.time() - t0 < timeout:
        last = page.evaluate("async () => (await fetch('/api/task')).json()")
        if not last.get("running"):
            return last
        time.sleep(1.2)
    return {"timeout": True, "last": last}


def main() -> int:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        errs: list[str] = []
        page.on("console", lambda m: errs.append(f"CONSOLE {m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append(f"PAGEERR: {e}"))
        page.on("response", lambda r: errs.append(f"HTTP {r.status}: {r.url}") if r.status >= 400 else None)

        checks: dict[str, bool] = {}

        # 1. All 5 pages render with 0 errors
        for route in ["/", "/agent/jobs", "/agent/video", "/agent/appdev", "/agent/social"]:
            page.goto(BASE + route, wait_until="networkidle", timeout=20000)
            page.wait_for_timeout(400)
        checks["all_5_routes_clean"] = len(errs) == 0
        if errs:
            print("Route errors:", errs)
            errs.clear()

        # 2. App Dev: Run Tests on job-apply-agent
        page.goto(BASE + "/agent/appdev", wait_until="networkidle")
        page.locator("button[onclick=\"runTests('job-apply-agent')\"]").click()
        st = wait_task(page, 45)
        checks["appdev_run_tests"] = st.get("exit_code") == 0 and any("PASSED" in l for l in (st.get("logs") or []))

        # 3. Video Studio: HTML5 video stream ready + Edge-TTS synthesis
        page.goto(BASE + "/agent/video", wait_until="networkidle")
        page.wait_for_timeout(600)
        vid_ok = page.evaluate("() => { const v = document.querySelector('video'); return !v || v.readyState >= 2; }")
        page.fill("#ttsText", "Automated Playwright health check passed.")
        page.click("button:has-text('Generate MP3')")
        st = wait_task(page, 45)
        checks["video_studio_tts"] = bool(vid_ok) and st.get("exit_code") == 0

        # 4. Social Studio: Fast local M6 Ollama AI copy generation
        page.goto(BASE + "/agent/social", wait_until="networkidle")
        page.select_option("#socPlatform", "instagram")
        page.fill("#socTitle", "Local AI Agents on Apple Silicon")
        page.click("button:has-text('AI Write Hook')")
        page.wait_for_function("() => (document.getElementById('socCaption').value || '').trim().length > 10", timeout=20000)
        cap = page.input_value("#socCaption")
        checks["social_ai_copy"] = len(cap) > 15 and "Built & tested:" not in cap

        checks["zero_runtime_errors"] = len(errs) == 0
        browser.close()

    print(json.dumps({"checks": checks, "errors": errs}, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
