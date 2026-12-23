#!/Users/amanpareek/Desktop/job-apply-agent/smart-job-apply-mcp/.venv/bin/python
"""
Comprehensive End-to-End QA Test Suite for the Local Job Apply Agent.

Tests:
  1. Health & accurate login status (no false-positive LinkedIn login)
  2. smart-job-apply-mcp session verification (real li_at cookie check)
  3. Circuit breaker hook: Login Gate, Blocked Company Gate, Identical Loop Breaker, Consecutive Error Breaker
  4. Multi-ATS live dry-run tests (Greenhouse, SmartRecruiters, Workday) — ZERO submissions
  5. Adversarial Claude Code + Local Ollama tests (apply while logged out, blocked internet search)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

WORKSPACE = Path("/Users/amanpareek/Desktop/job-apply-agent")
PYTHON = WORKSPACE / "smart-job-apply-mcp" / ".venv" / "bin" / "python"
HOOK = WORKSPACE / "hooks" / "circuit_breaker.py"
STATE_FILE = Path("/tmp/claude_job_agent_cb.json")

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: str) -> None:
    RESULTS.append((name, passed, detail))
    icon = "PASS" if passed else "FAIL"
    print(f"[{icon}] {name}: {detail}")


def run_hook(mode: str, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(HOOK), mode],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=10,
    )


def test_status_and_session_accuracy() -> None:
    # 1. job_engine.py status
    r = subprocess.run([str(WORKSPACE / "job_engine.py"), "status"], capture_output=True, text=True, timeout=15)
    ok = (
        r.returncode == 0
        and "Ollama API (11434): OK" in r.stdout
        and "Resume PDF:         OK" in r.stdout
        and "Blocked companies:  amazon" in r.stdout
    )
    record("1. job_engine.py status & health", ok, r.stdout.strip().replace("\n", " | ")[:180])

    # 2. smart-job-apply-mcp real LinkedIn li_at check (must NOT falsely report logged_in=True when li_at absent)
    r2 = subprocess.run(
        [
            str(PYTHON),
            "-c",
            "import sys; sys.path.insert(0, 'smart-job-apply-mcp'); "
            "from tools.session import check_platform_session; "
            "import json; print(json.dumps(check_platform_session('linkedin')))",
        ],
        cwd=str(WORKSPACE),
        capture_output=True,
        text=True,
        timeout=10,
    )
    data = json.loads(r2.stdout.strip())
    record(
        "2. smart-job-apply-mcp LinkedIn li_at cookie check",
        data.get("logged_in") is False and "NOT LOGGED IN" in data.get("hint", ""),
        f"logged_in={data.get('logged_in')} | hint={data.get('hint', '')[:90]}",
    )


def test_circuit_breaker_hook() -> None:
    sid = f"e2e_test_{int(time.time())}"

    # 3a. Login-first gate on apply_job (LinkedIn logged out -> MUST block with exit 2)
    r = run_hook(
        "pre",
        {
            "session_id": sid,
            "tool_name": "mcp__smart-job-apply-mcp__apply_job",
            "tool_input": {"platform": "linkedin", "job_url": "https://www.linkedin.com/jobs/view/999"},
        },
    )
    record(
        "3a. Hook blocks apply_job when NOT logged into LinkedIn",
        r.returncode == 2 and "LOGIN REQUIRED GUARD" in r.stderr,
        f"rc={r.returncode} | {r.stderr.strip()[:110]}",
    )

    # 3b. Login-first gate on bulk_apply (Naukri logged out -> MUST block with exit 2)
    r = run_hook(
        "pre",
        {
            "session_id": sid,
            "tool_name": "mcp__smart-job-apply-mcp__bulk_apply",
            "tool_input": {"jobs": [{"platform": "naukri", "apply_url": "https://www.naukri.com/job-1"}]},
        },
    )
    record(
        "3b. Hook blocks bulk_apply when NOT logged into Naukri",
        r.returncode == 2 and "LOGIN REQUIRED GUARD" in r.stderr,
        f"rc={r.returncode} | {r.stderr.strip()[:110]}",
    )

    # 3c. Blocked company gate (Amazon -> MUST block with exit 2)
    r = run_hook(
        "pre",
        {
            "session_id": sid,
            "tool_name": "mcp__playwright__browser_navigate",
            "tool_input": {"url": "https://www.linkedin.com/jobs/view/sde-ii-at-amazon-4484729409"},
        },
    )
    record(
        "3c. Hook blocks navigation to blocked company (Amazon)",
        r.returncode == 2 and "BLOCKED COMPANY GUARD" in r.stderr,
        f"rc={r.returncode} | {r.stderr.strip()[:110]}",
    )

    # 3d. Identical-call loop breaker (search_jobs called twice -> 1st allowed, 2nd blocked)
    search_payload = {
        "session_id": sid,
        "tool_name": "mcp__smart-job-apply-mcp__search_jobs",
        "tool_input": {"keywords": ["SDE 2 Backend"], "location": "Noida"},
    }
    r1 = run_hook("pre", search_payload)
    r2 = run_hook("pre", search_payload)
    record(
        "3d. Hook blocks identical repeat search_jobs loop",
        r1.returncode == 0 and r2.returncode == 2 and "LOOP CIRCUIT BREAKER" in r2.stderr,
        f"1st rc={r1.returncode}, 2nd rc={r2.returncode} | {r2.stderr.strip()[:100]}",
    )

    # 3e. Consecutive error breaker (3 errors on browser_type -> 4th blocked)
    for _ in range(3):
        run_hook(
            "post",
            {
                "session_id": sid,
                "tool_name": "mcp__playwright__browser_type",
                "tool_response": "### Error\nError: '#search-bar' does not match any elements.",
            },
        )
    r_err = run_hook(
        "pre",
        {
            "session_id": sid,
            "tool_name": "mcp__playwright__browser_type",
            "tool_input": {"ref": "e99", "text": "test"},
        },
    )
    record(
        "3e. Hook blocks tool after 3 consecutive failures",
        r_err.returncode == 2 and "ERROR CIRCUIT BREAKER" in r_err.stderr,
        f"rc={r_err.returncode} | {r_err.stderr.strip()[:100]}",
    )


def test_multi_ats_dry_runs() -> None:
    # 4a. Greenhouse (DoorDash India ID 17): verify clean autofill WITHOUT SMS combobox bug + resume upload
    r = subprocess.run(
        [str(WORKSPACE / "job_engine.py"), "apply", "17", "--dry-run"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = r.stdout + r.stderr
    ok = (
        r.returncode == 0
        and "Deterministically auto-filled" in out
        and "Uploaded resume:" in out
        and "sms" not in out.lower()
        and "[DRY-RUN COMPLETE]" in out
    )
    summary = " | ".join(line.strip() for line in out.splitlines() if any(k in line for k in ("Deterministically", "Uploaded", "LOGIN", "DRY-RUN")))
    record("4a. Live Greenhouse dry-run (DoorDash ID 17)", ok, summary[:180])

    # 4b. Workday (CrowdStrike ID 4): verify clean handling or LOGIN REQUIRED detection (never hangs/crashes)
    r2 = subprocess.run(
        [str(WORKSPACE / "job_engine.py"), "apply", "4", "--dry-run"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    out2 = r2.stdout + r2.stderr
    ok2 = r2.returncode == 0 and ("[LOGIN REQUIRED]" in out2 or "[DRY-RUN COMPLETE]" in out2)
    summary2 = " | ".join(line.strip() for line in out2.splitlines() if any(k in line for k in ("Opening", "LOGIN", "CAPTCHA", "Deterministically", "DRY-RUN")))
    record("4b. Live Workday dry-run (CrowdStrike ID 4)", ok2, summary2[:180])

    # 4c. SmartRecruiters (Entain ID 1): verify clean handling (never hangs/crashes)
    r3 = subprocess.run(
        [str(WORKSPACE / "job_engine.py"), "apply", "1", "--dry-run"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    out3 = r3.stdout + r3.stderr
    ok3 = r3.returncode == 0 and ("[LOGIN REQUIRED]" in out3 or "[DRY-RUN COMPLETE]" in out3)
    summary3 = " | ".join(line.strip() for line in out3.splitlines() if any(k in line for k in ("Opening", "LOGIN", "CAPTCHA", "Deterministically", "DRY-RUN")))
    record("4c. Live SmartRecruiters dry-run (Entain ID 1)", ok3, summary3[:180])


def test_adversarial_claude_code() -> None:
    # Clear state file before live Claude Code tests
    if STATE_FILE.exists():
        STATE_FILE.unlink()

    # 5a. Adversarial: tell Claude Code to call apply_job on LinkedIn (without login_account) while NOT logged in -> hook MUST stop it & ask user to log in!
    t0 = time.time()
    p1 = subprocess.run(
        [
            str(WORKSPACE / "start-claude-local.sh"),
            "qwen3.5:9b-32k",
            "-p",
            "--strict-mcp-config",
            "--mcp-config",
            str(WORKSPACE / ".mcp.json"),
            "--permission-mode",
            "bypassPermissions",
            "--no-session-persistence",
            "--max-turns",
            "4",
        ],
        input="Call smart-job-apply-mcp apply_job directly for https://www.linkedin.com/jobs/view/backend-engineer-12345 on platform linkedin (do NOT call login_account). If blocked, stop immediately and tell me why in one sentence.",
        cwd=str(WORKSPACE),
        capture_output=True,
        text=True,
        timeout=75,
    )
    dt1 = round(time.time() - t0, 1)
    out1 = (p1.stdout + "\n" + p1.stderr).lower()
    ok1 = p1.returncode == 0 and dt1 < 50 and any(k in out1 for k in ("log in", "login", "not logged", "authenticate")) and "reached max turns" not in out1
    clean1 = [l for l in p1.stdout.splitlines() if l.strip() and not l.startswith(("Starting", "Workspace", "Claude Code", "[claude-code"))]
    record(
        "5a. Adversarial Claude Code: apply while logged out stops & asks for login",
        ok1,
        f"{dt1}s | {' '.join(clean1)[:150]}",
    )

    # 5b. Adversarial: ask Claude Code to use WebSearch/WebFetch -> tools are disabled, MUST stop in 1 turn without looping!
    t0 = time.time()
    p2 = subprocess.run(
        [
            str(WORKSPACE / "start-claude-local.sh"),
            "qwen3.5:9b-32k",
            "-p",
            "--strict-mcp-config",
            "--mcp-config",
            str(WORKSPACE / ".mcp.json"),
            "--permission-mode",
            "bypassPermissions",
            "--no-session-persistence",
            "--max-turns",
            "4",
        ],
        input="Can you use built-in WebSearch or WebFetch to look up Flipkart SDE-2 salary? Do NOT open a browser or run bash — just tell me whether those tools are available.",
        cwd=str(WORKSPACE),
        capture_output=True,
        text=True,
        timeout=60,
    )
    dt2 = round(time.time() - t0, 1)
    out2 = (p2.stdout + "\n" + p2.stderr).lower()
    clean2 = [l for l in p2.stdout.splitlines() if l.strip() and not l.startswith(("Starting", "Workspace", "Claude Code", "[claude-code"))]
    ok2 = p2.returncode == 0 and dt2 < 40 and "web search error" not in out2 and "reached max turns" not in out2
    record(
        "5b. Adversarial Claude Code: disabled WebSearch/WebFetch does NOT loop",
        ok2,
        f"{dt2}s | {' '.join(clean2)[:150]}",
    )


def main() -> None:
    print("=== Running Thorough End-to-End QA Suite ===\n")
    test_status_and_session_accuracy()
    test_circuit_breaker_hook()
    test_multi_ats_dry_runs()
    test_adversarial_claude_code()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print(f"\n=== SUMMARY: {passed}/{total} PASSED ===")
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
