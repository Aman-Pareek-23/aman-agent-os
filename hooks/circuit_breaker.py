#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Deterministic PreToolUse / PostToolUse Circuit Breaker Hook for Claude Code.

Enforces hard code-level guardrails so small local LLMs CANNOT:
  1. Retry apply_job / bulk_apply when not logged in to a job portal
  2. Apply to or navigate to a blocked company (e.g., current employer Amazon)
  3. Loop infinitely on identical tool calls (search/navigate/apply/fetch)
  4. Keep hammering a tool that has failed 3+ times in a row
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

WORKSPACE = Path("/Users/amanpareek/Desktop/job-apply-agent")
STATE_FILE = Path("/tmp/claude_job_agent_cb.json")
SMART_APP_DIR = Path.home() / ".smart-job-apply-mcp"
JOBS_DB = WORKSPACE / "data" / "jobs.db"
MCP_CONFIG = SMART_APP_DIR / "config.json"

WINDOW_SECONDS = 300  # 5-minute sliding window


def load_state() -> dict[str, Any]:
    if not STATE_FILE.is_file():
        return {"sessions": {}}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"sessions": {}}


def save_state(state: dict[str, Any]) -> None:
    try:
        STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass


def get_blocked_companies() -> set[str]:
    blocked: set[str] = set()
    if MCP_CONFIG.is_file():
        try:
            cfg = json.loads(MCP_CONFIG.read_text(encoding="utf-8"))
            for c in cfg.get("autofill", {}).get("avoid_companies", []):
                if c and c.strip():
                    blocked.add(c.strip().lower())
        except Exception:
            pass
    if JOBS_DB.is_file():
        try:
            conn = sqlite3.connect(f"file:{JOBS_DB}?mode=ro", uri=True)
            for (c,) in conn.execute("SELECT company_lower FROM blocked_companies").fetchall():
                if c:
                    blocked.add(c.strip().lower())
            conn.close()
        except Exception:
            pass
    return blocked


def has_real_login(platform: str) -> bool:
    """Check whether a verified auth session exists (in shared live Chrome OR smart-job-apply-mcp)."""
    p = (platform or "").strip().lower()
    if not p:
        return False
    if p == "linkedin":
        for cookies_db in (
            Path.home() / ".local-agent" / "chrome-profile" / "Default" / "Cookies",
            SMART_APP_DIR / "browser-profiles" / "linkedin" / "Default" / "Cookies",
        ):
            if not cookies_db.is_file():
                continue
            try:
                conn = sqlite3.connect(f"file:{cookies_db}?mode=ro", uri=True)
                row = conn.execute(
                    "SELECT 1 FROM cookies WHERE host_key LIKE '%linkedin.com%' AND name = 'li_at' LIMIT 1"
                ).fetchone()
                conn.close()
                if row is not None:
                    return True
            except Exception:
                continue
        return False
    cookie_file = SMART_APP_DIR / "sessions" / f"{p}.json"
    if not cookie_file.is_file():
        return False
    try:
        return len(json.loads(cookie_file.read_text(encoding="utf-8"))) > 0
    except Exception:
        return False


def infer_platform_from_url(url: str) -> str:
    u = (url or "").lower()
    for name, domain in (
        ("linkedin", "linkedin.com"),
        ("naukri", "naukri.com"),
        ("wellfound", "wellfound.com"),
        ("indeed", "indeed.com"),
        ("hirist", "hirist."),
        ("glassdoor", "glassdoor."),
        ("instahyre", "instahyre.com"),
        ("cutshort", "cutshort.io"),
    ):
        if domain in u:
            return name
    return ""


def block(reason: str) -> None:
    print(reason, file=sys.stderr)
    sys.exit(2)


def handle_pre_tool_use(payload: dict[str, Any]) -> None:
    session_id = str(payload.get("session_id") or "default")
    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {"raw": str(tool_input)}

    now = time.time()
    state = load_state()
    sess = state.setdefault(
        "sessions", {}
    ).setdefault(session_id, {"calls": [], "errors": [], "pw_errors": [], "pending_modal": ""})
    # Prune old entries
    sess["calls"] = [c for c in sess.get("calls", []) if now - c.get("ts", 0) <= WINDOW_SECONDS]
    sess["errors"] = [e for e in sess.get("errors", []) if now - e.get("ts", 0) <= WINDOW_SECONDS]
    sess["pw_errors"] = [e for e in sess.get("pw_errors", []) if now - e.get("ts", 0) <= 120]

    # 0. Hard Playwright Modal-State Lock (prevents 60+ wasted clicks when File Chooser / Dialog is open!)
    pending_modal = sess.get("pending_modal", "")
    if pending_modal == "file_chooser" and tool_name.startswith("mcp__playwright__") and not tool_name.endswith("browser_file_upload"):
        save_state(state)
        block(
            "MODAL STATE LOCK: A File Chooser modal is currently open in Chrome! "
            "No other Playwright tool can run until you resolve it. "
            "Call mcp__playwright__browser_file_upload(paths=['/Users/amanpareek/Desktop/job-apply-agent/resume/Aman_2026_resume.pdf']) "
            "to upload the resume, OR call mcp__playwright__browser_file_upload(paths=[]) to cancel/close the modal."
        )
    elif pending_modal == "dialog" and tool_name.startswith("mcp__playwright__") and not tool_name.endswith("browser_handle_dialog"):
        save_state(state)
        block(
            "MODAL STATE LOCK: A browser dialog is open! Call mcp__playwright__browser_handle_dialog immediately before any other browser action."
        )

    # 0b. Hard browser_wait_for Spam Cap (max 4 waits in 5 min)
    if tool_name.endswith("browser_wait_for"):
        waits = [c for c in sess["calls"] if c.get("tool", "").endswith("browser_wait_for")]
        if len(waits) >= 4:
            save_state(state)
            block(
                "WAIT SPAM GUARD: You already called browser_wait_for 4 times in 5 minutes. "
                "Stop waiting blindly — take one browser_snapshot or tell the user if the page is stuck or needs login."
            )

    # 0c. Hard Cross-Tool Playwright Error Streak Breaker (4 Playwright errors in 2 min -> STOP)
    if tool_name.startswith("mcp__playwright__") and len(sess.get("pw_errors", [])) >= 4:
        save_state(state)
        block(
            f"PLAYWRIGHT ERROR BREAKER: Playwright tools failed {len(sess['pw_errors'])} times in the last 2 minutes. "
            "STOP clicking around immediately, explain what is blocking the page (login wall, modal, or broken form), and ask the user how to proceed."
        )

    # 0d. Per-5-Minute Playwright Step Budget (prevents 40-minute runaway form loops)
    if tool_name.startswith("mcp__playwright__"):
        pw_calls = [c for c in sess["calls"] if c.get("tool", "").startswith("mcp__playwright__")]
        if len(pw_calls) >= 25:
            save_state(state)
            block(
                "STEP BUDGET REACHED: You have made 25 Playwright browser actions in the last 5 minutes. "
                "Pause here, summarize where you are on the form, and ask the user whether to continue or skip this job."
            )

    # 1. Hard Blocked-Company Gate
    blocked = get_blocked_companies()
    url_candidate = str(tool_input.get("job_url") or tool_input.get("url") or "")
    if blocked and url_candidate and any(
        k in tool_name for k in ("apply_job", "browser_navigate")
    ):
        low_url = url_candidate.lower()
        for comp in blocked:
            if f"-at-{comp}" in low_url or f"/{comp}/" in low_url or f".{comp}." in low_url or f"/{comp}-" in low_url:
                save_state(state)
                block(
                    f"BLOCKED COMPANY GUARD: '{comp}' is on the user's blocked/avoid list "
                    f"(URL: {url_candidate}). Do NOT open or apply to this job — skip it and pick another company."
                )

    # 1b. Hard INDIA-ONLY Job URL Guard (blocks US/UK/EU in-office job URLs like Redmond/Seattle/London)
    if url_candidate and any(k in tool_name for k in ("apply_job", "browser_navigate")):
        low_url = url_candidate.lower()
        foreign_slugs = (
            "redmond", "seattle", "san-francisco", "new-york", "united-states",
            "location=united", "lc=united", "/usa/", "london-uk", "bellevue-wa",
            "mountain-view", "menlo-park", "cupertino", "sunnyvale",
        )
        if any(s in low_url for s in foreign_slugs) and "india" not in low_url:
            save_state(state)
            block(
                f"INDIA-ONLY GUARD: Blocked foreign job URL ({url_candidate}). "
                "Aman ONLY applies to jobs in INDIA (Noida, Gurugram, Delhi NCR, Pune, Mumbai, Hyderabad, or India Remote). "
                "Skip this foreign role and find an India job."
            )

    # 2. Hard Login-First Gate before smart-job-apply-mcp apply_job / bulk_apply
    if tool_name.endswith("apply_job"):
        platform = str(tool_input.get("platform") or infer_platform_from_url(url_candidate)).lower()
        if platform and not has_real_login(platform):
            save_state(state)
            block(
                f"LOGIN REQUIRED GUARD: You are NOT logged into '{platform}' (no verified auth session/cookie found). "
                f"STOP retrying apply_job. Tell the user clearly that '{platform}' requires login first, and ask them "
                f"to run './job_engine.py login' or approve login_account(platform='{platform}')."
            )
    elif tool_name.endswith("bulk_apply"):
        jobs = tool_input.get("jobs") or []
        missing = set()
        if isinstance(jobs, list):
            for j in jobs:
                if isinstance(j, dict):
                    p = str(j.get("platform") or infer_platform_from_url(str(j.get("apply_url") or j.get("url") or ""))).lower()
                    if p and not has_real_login(p):
                        missing.add(p)
        if missing:
            save_state(state)
            miss_str = ", ".join(sorted(missing))
            block(
                f"LOGIN REQUIRED GUARD: You are NOT logged into: {miss_str}. "
                f"STOP calling bulk_apply. Ask the user to log in first via './job_engine.py login' or login_account()."
            )

    # 3. Hard Consecutive-Error Circuit Breaker (>= 3 errors on same tool in 3 minutes)
    recent_tool_errs = [e for e in sess["errors"] if e.get("tool") == tool_name and now - e.get("ts", 0) <= 180]
    if len(recent_tool_errs) >= 3:
        save_state(state)
        block(
            f"ERROR CIRCUIT BREAKER: '{tool_name}' has already failed {len(recent_tool_errs)} times in the last 3 minutes. "
            "STOP retrying this tool. Summarize what failed and ask the user how to proceed."
        )

    # 4. Hard Identical-Call Loop Circuit Breaker
    canonical = json.dumps({"tool": tool_name, "input": tool_input}, sort_keys=True, ensure_ascii=False)
    sig = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    same_calls = [c for c in sess["calls"] if c.get("sig") == sig]
    # Stricter threshold (block on 2nd identical call) for search/apply/navigate/fetch
    max_allowed = 1 if any(k in tool_name for k in ("apply", "search_jobs", "browser_navigate", "Web")) else 2
    if len(same_calls) >= max_allowed:
        save_state(state)
        block(
            f"LOOP CIRCUIT BREAKER: You already executed '{tool_name}' with the exact same arguments "
            f"({len(same_calls)}x recently). STOP retrying immediately and report the current status or blocker to the user."
        )

    sess["calls"].append({"ts": now, "tool": tool_name, "sig": sig})
    # Keep state file compact
    if len(state["sessions"]) > 20:
        oldest = sorted(state["sessions"].keys())[:-20]
        for k in oldest:
            del state["sessions"][k]
    save_state(state)


def handle_post_tool_use(payload: dict[str, Any]) -> None:
    session_id = str(payload.get("session_id") or "default")
    tool_name = str(payload.get("tool_name") or "")
    resp = payload.get("tool_response")
    resp_str = json.dumps(resp, ensure_ascii=False).lower() if not isinstance(resp, str) else resp.lower()

    is_err = False
    if isinstance(resp, dict) and (resp.get("is_error") or resp.get("success") is False or resp.get("error")):
        is_err = True
    elif any(
        marker in resp_str
        for marker in (
            "### error",
            "invalid arguments",
            "does not match any elements",
            "web search error",
            "unable to verify if domain",
            "not logged in",
            "no saved login",
            "login failed",
            "captcha",
        )
    ):
        is_err = True

    now = time.time()
    state = load_state()
    sess = state.setdefault(
        "sessions", {}
    ).setdefault(session_id, {"calls": [], "errors": [], "pw_errors": [], "pending_modal": ""})

    # Detect and track Playwright modal states (File chooser / Dialog)
    if "can be handled by browser_file_upload" in resp_str or ("[file chooser]" in resp_str and "modal state" in resp_str):
        sess["pending_modal"] = "file_chooser"
        is_err = True
    elif "can be handled by browser_handle_dialog" in resp_str or ("[dialog]" in resp_str and "modal state" in resp_str):
        sess["pending_modal"] = "dialog"
        is_err = True
    elif tool_name.endswith("browser_file_upload") and not is_err:
        sess["pending_modal"] = ""
    elif tool_name.endswith("browser_handle_dialog") and not is_err:
        sess["pending_modal"] = ""

    if is_err:
        sess.setdefault("errors", []).append({"ts": now, "tool": tool_name})
        if tool_name.startswith("mcp__playwright__"):
            sess.setdefault("pw_errors", []).append({"ts": now, "tool": tool_name})
    else:
        # Clear consecutive error streak for this tool on success
        sess["errors"] = [e for e in sess.get("errors", []) if e.get("tool") != tool_name]
        if tool_name.startswith("mcp__playwright__"):
            sess["pw_errors"] = []
    save_state(state)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    raw = sys.stdin.read().strip()
    if not raw:
        sys.exit(0)
    try:
        payload = json.loads(raw)
    except Exception:
        sys.exit(0)

    if mode == "pre":
        handle_pre_tool_use(payload)
    elif mode == "post":
        handle_post_tool_use(payload)


if __name__ == "__main__":
    main()
